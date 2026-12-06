# Audio analysis

Analyze local audio/video recordings using Gemini's audio understanding.
The tool sends the sound itself, asks for timestamped musical observations,
and saves Markdown plus JSON reports. It does not generate music.

This directory is self-contained. Dependencies are pinned in uv.lock and
installed into its own .venv. Existing scripts in the parent repo are unaffected.

## Requirements

- Python 3.11+, [uv](https://docs.astral.sh/uv/), and FFmpeg/FFprobe on PATH.
- A [Gemini API key](https://aistudio.google.com/apikey) for actual analysis.

The existing WSL Ubuntu environment already has Python, uv, FFmpeg and FFprobe.

## Run from WSL

~~~bash
cd /mnt/c/Users/achru/code/scripts/audio-analysis
uv sync --frozen
~~~

Verify local processing without credentials or an upload:

~~~bash
uv run --frozen python analyze_audio.py \
  "/mnt/c/Users/achru/Downloads/remi-wolf/Remi Wolf - Sexy Villain (Official Video) [V4FGW93j974].mp4" \
  --start 0:30 --duration 0:30 --dry-run
~~~

Open the .env file next to analyze_audio.py and fill in the key:

~~~dotenv
GEMINI_API_KEY=your_actual_key
~~~

On Windows the file is:
C:\Users\achru\code\scripts\audio-analysis\.env

The same file is used from WSL and Windows. It is ignored by Git and is read
relative to the script, regardless of your terminal's current directory.
The script reads only this file for its API key; it does not read or set global
GEMINI_API_KEY or GOOGLE_API_KEY variables. Quotes and comments are supported.

If you previously exported a key in your open WSL terminal, clear it there:

~~~bash
unset GEMINI_API_KEY
~~~

The temporary export was only in that terminal, so another process cannot clear
it for you. Closing that terminal also discards the variable.

Analyze a recording:

~~~bash
uv run --frozen python analyze_audio.py \
  "/mnt/c/Users/achru/Downloads/remi-wolf/Remi Wolf - Sexy Villain (Official Video) [V4FGW93j974].mp4"
~~~

Ask a focused question about a selected interval:

~~~bash
uv run --frozen python analyze_audio.py \
  "/mnt/c/Users/achru/Downloads/remi-wolf/Remi Wolf - Sexy Villain (Official Video) [V4FGW93j974].mp4" \
  --question "Describe the vocal phrasing, bass groove, and backing vocals." \
  --start 0:30 --duration 1:00
~~~

Analyze the downloaded collection:

~~~bash
uv run --frozen python analyze_audio.py /mnt/c/Users/achru/Downloads/remi-wolf
~~~

Each file is analyzed separately, in sorted order, with one request per file.
Use a quoted glob to select a subset. Directories are not searched recursively.
The tool does not perform a combined comparison request; its reports can be
read together for that purpose.

Reports are saved in reports/<UTC timestamp>/, as numbered .md and .json files.
They include original paths, analyzed intervals, the model, interaction ID,
and token usage. Change the parent with --output-dir.
Existing reports are never overwritten. JSON excludes embedded audio and keys.

## Windows use

The Python code accepts native Windows paths as well. Python, uv, and FFmpeg
must be available on Windows. Windows uv was not installed during this setup.
A WSL .venv cannot be used by Windows Python; use a separate environment:

~~~powershell
Set-Location C:\Users\achru\code\scripts\audio-analysis
$env:UV_PROJECT_ENVIRONMENT = ".venv-windows"
uv sync --frozen
uv run --frozen python analyze_audio.py "C:\Users\achru\Downloads\remi-wolf" --dry-run
~~~

## Behavior and limits

- Credential source: the program-local .env file only, with GEMINI_API_KEY.
- Default model: gemini-4-hydrogen; configurable with --model.
- Uses the current Interactions API via the pinned official Google SDK.
- Uses the SDK-supported HTTPX transport with HTTP/1.1 and normal TLS certificate
  verification. This avoids a TLS record failure observed with its default
  HTTPX2 transport in this environment. Automatic retries remain disabled.
- Extracts metadata-free MP3 at 192 kbps and 48 kHz; preserves mono/stereo.
  Surround audio is rejected instead of being silently downmixed.
- Does not transmit filenames, paths, tags or artwork. It sends the question
  and extracted sound, asking for observations grounded in audible evidence.
- Each extracted file may be up to 14 MiB, keeping base64 audio below the
  documented 20 MB request limit. For longer recordings, choose --start and
  --duration. There is no silent truncation.
- Timestamps are approximate and relative to the chosen clip; reports record
  its source offset. Tempo/key/instrument descriptions are model observations,
  not measured values.
- All sources are validated and extracted before any API call. --dry-run
  performs the complete local workflow without constructing an API client.
- Original files stay untouched. Temporary extracts are removed on normal
  completion, failure or keyboard interruption.
- Real analysis sends audio to Google and uses Gemini quota, separate from
  ChatGPT and Suno. Model availability depends on the API key.
- store=false disables stored Interaction history; Google's other API
  data-processing terms still apply.
- No automatic retries or continuation. Auth/quota errors, timeouts,
  incomplete/blocked responses and other failures stop the batch. Completed
  reports remain available.
- A timeout may occur after Google received and billed a request. Check usage
  before manually retrying.
- Credentials are redacted from errors. Exit codes: 0 success, 1 failure,
  2 argument error, 130 cancellation.

## Verify without Google access

~~~bash
uv run --frozen python -m unittest discover -s tests -v
uv run --frozen ruff check .
uv run --frozen ruff format --check .
~~~

Tests send actual SDK HTTP requests to an in-process stand-in, not Google.
They exercise audio payloads, response parsing, no retries for HTTP
401/403/429/503, and rejection of incomplete results. A real stereo fixture
tests FFmpeg extraction. These checks do not establish Google model access
or the quality of musical observations; a real one-song run still needs a key.

## Owning API references

- [Google audio understanding](https://aistudio.google.com/docs/audio)
- [Interactions API](https://aistudio.google.com/docs/interactions-overview)
- [Official Python SDK](https://googleapis.github.io/python-genai/)
