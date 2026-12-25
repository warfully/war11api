# war11api

Turn text into speech with the ElevenLabs API: one Python file, nothing to install besides Python.
This is an unofficial tool, not made by ElevenLabs. You need your own ElevenLabs account and API key.

**Want an AI to run it for you?** Give this folder (or just `AI_INSTRUCTIONS.md` and `eleven.py`) to Claude, ChatGPT,
Codex, Gemini or another AI and say what you want. Never give it your `keys.txt`, and never paste your key in a chat.

## What's in the folder

| | |
|---|---|
| `README.md` | This guide |
| `AI_INSTRUCTIONS.md` | The guide for an AI (`CLAUDE.md` and `AGENTS.md` only point to it) |
| `Credits.bat` | Double-click to see your credits (Windows) |
| `eleven.py` | The tool |
| `keys.txt` | Your API keys. Made the first time you run the tool. Private |
| `scripts/` | Put the texts you want read here. Has two examples |
| `audio/` | Your finished audio lands here |

## Setup (once)

1. Install Python 3.9 or newer: https://www.python.org/downloads/
   (on Windows, tick "Add python.exe to PATH" in the installer).
2. Create an API key: https://elevenlabs.io/app/developers/api-keys
   If you limit what the key may do, allow text to speech, and reading of voices, models and user.
3. Windows: double-click `Credits.bat`. Mac or Linux: open a terminal in this folder and run `python3 eleven.py credits`.
   The first time, this makes a file called `keys.txt`.
4. Open `keys.txt`, paste your key on the empty line, save, and do step 3 again. You should see your credits.

## Use

Open a terminal in this folder (Windows: right-click the folder, "Open in Terminal"). On Mac and Linux, write `python3`
instead of `python`.

| What you want | Command | Credits |
|---|---|---|
| See your credits | `python eleven.py credits` | free |
| Check every key | `python eleven.py status` | free |
| List your voices | `python eleven.py voices` | free |
| List the models | `python eleven.py models` | free |
| Make a tiny test clip | `python eleven.py test` | about 2 per key |
| Say something | `python eleven.py say "Hello there"` | about 1 per character |
| Read a text file | `python eleven.py say --file scripts/example_speech.txt --voice "Voice name"` | about 1 per character |
| Several voices | `python eleven.py dialogue scripts/example_dialogue.txt --narrator "Voice A" --voice anna="Voice B"` | about 1 per character |

Audio is saved in the `audio` folder as `speech_001.mp3`, `speech_002.mp3` and so on, so a new take never replaces an
old one. To choose the name yourself, add `-o audio/my_name.mp3` (this one does replace a file with the same name).

`python eleven.py say --help` shows every setting (stability, speed, language, model, audio format).

With the default model, `eleven_v4`, you can write emotions in square brackets: `[whispers] Don't move.`

### Several voices

Write the script in a text file saved as UTF-8. Put the character's name in braces right before the quote:

```
Anna looked up. {anna}"Who's there?"
Nobody answered. {anna}"[whispers] Hello?"
```

Everything else is read by the narrator. Scripts over about 1,900 characters are made in parts and joined, which needs
[ffmpeg](https://ffmpeg.org/download.html).

## Good to know

- **Voices.** Without `--voice`, the first voice on your account is used. "No voices yet"? Make one on the ElevenLabs
  website. On the free plan, ElevenLabs does not allow Voice Library voices through the API, so make your own with
  Voice Design. ElevenLabs says its old default voices stop working after December 31, 2026.
- **Several keys.** `keys.txt` can hold more than one, for example a personal and a work key. They are tried from top to
  bottom, and the next one is used when a key fails or is short of credits. ElevenLabs does not allow making several
  accounts to get more free credits, and if it has blocked an account, this tool stops.
- **Selling or monetizing.** ElevenLabs does not allow commercial use of audio made on the free plan.
- **Sharing this folder.** Delete `keys.txt` from the copy first. Anyone who has your key can spend your credits.

## If something goes wrong

| Message | What to do |
|---|---|
| wrong, expired or deleted key | Create a new key and put it in `keys.txt` |
| this is the key's ID | Copy the key itself (starts with `sk_`); it is shown only when you create it |
| missing a permission | Edit the key on the website and allow what the message names |
| not enough credits | Use a shorter text, or wait for the reset date in `status` |
| no voice called ... | Run `python eleven.py voices` and copy the exact name or ID |
| ElevenLabs has blocked this account | Contact ElevenLabs support |
| python is not recognized | Install Python (setup step 1), or write `py` instead of `python` |

ElevenLabs' rules: [terms](https://elevenlabs.io/terms-of-use), [use policy](https://elevenlabs.io/use-policy).
