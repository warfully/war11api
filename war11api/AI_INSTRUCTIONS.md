# Instructions for the AI using this folder

You were given a small tool that makes speech with the ElevenLabs API. Read this file, then do what the user asks with
`eleven.py`. You don't need to read the code unless you have to change it.

## Files

| File | What it is |
|---|---|
| `eleven.py` | The whole tool: command line and Python module. Python 3.9+, standard library only |
| `keys.txt` | The user's API keys. Made by the first run. Private |
| `scripts/` | Texts to read. Save the user's scripts here. Has `example_speech.txt` and `example_dialogue.txt` |
| `audio/` | Finished audio lands here |
| `Credits.bat` | Windows double-click window that shows the credits left |
| `README.md` | The guide for people |

## Rules

1. **Never see the key.** Don't open, print, search or copy `keys.txt`, and don't ask the user to paste a key in the
   chat. The user puts it in `keys.txt` themselves. To check it works, run `python eleven.py status`: it shows only the
   last 4 characters. If a key does appear in the chat, tell the user to delete it on the ElevenLabs website and make a
   new one.
2. **Generating costs credits.** `say`, `dialogue` and `test` spend them; `credits`, `status`, `voices` and `models` are
   free. Before a long text, a batch, or a second take the user didn't ask for, tell them the cost (about 1 credit per
   character, half with the flash, turbo and conversational models) and wait for a yes.
3. **Never repeat a paid call blindly.** If a run ends with an error or a timeout, read the message, look for the output
   file, and check `credits` first.
4. **Don't overwrite audio.** Without `-o`, every take gets a new number in `audio/` (`speech_001.mp3`, `speech_002.mp3`).
   `-o` replaces an existing file without asking, so use a new name each time.
5. **Follow ElevenLabs' rules.** Don't suggest extra accounts for more free credits, or ways around a block or limit.
   Audio made on the free plan is not for commercial use: say so if the user plans to sell or monetize it. Clone a
   person's voice only with their permission.

## If you can't run commands

In a chat without a terminal, don't pretend you ran anything. Give the user the exact command to run in this folder, one
at a time, and ask them to paste back the output (it never contains a full key).

## Start here

1. Run `python eleven.py status` in this folder. On Mac and Linux use `python3`; on Windows, if `python` is missing, `py`.
2. "First run: I made ... keys.txt" or "There is no API key": ask the user to create a key at
   https://elevenlabs.io/app/developers/api-keys, paste it into `keys.txt` and save. Then run `status` again.
3. Run `python eleven.py voices` and pick a voice with the user. Use its exact name or, better, its ID.
4. For a long text, make one short sentence first so the user can approve the voice.

A key can also come from the environment variable `ELEVENLABS_API_KEY`; it is used when `keys.txt` has no key.

## What to run

| The user wants | Command |
|---|---|
| Credits left | `python eleven.py credits` |
| Check the keys, plan, reset date | `python eleven.py status` |
| Voices and their IDs | `python eleven.py voices` |
| Models and length limits | `python eleven.py models` |
| Speech from a short text | `python eleven.py say "Hello there" --voice VOICE` |
| Speech from a longer text | `python eleven.py say --file scripts/NAME.txt --voice VOICE` |
| Several voices | `python eleven.py dialogue scripts/NAME.txt --narrator VOICE --voice anna=VOICE` |
| Check that a key makes sound | `python eleven.py test` |

Prefer `--file` for anything with quotes, line breaks or special characters: the shell can't damage it. Save the file as
UTF-8. Success prints `Saved` with the path of the file and exits with code 0. Errors start with `ERROR:` and exit with code 1; a wrong
command line exits with code 2.

### Settings for `say`

| Option | Meaning | Default |
|---|---|---|
| `-o` | Output file | next free number in `audio/` |
| `--voice` | Voice name, start of a name, or 20-character ID | first voice on the account |
| `--model` | Model ID (`models` lists them) | `eleven_v4` |
| `--stability` | 0 = most expressive, 1 = most even | 0.5 |
| `--similarity` | How close to the original voice, 0 to 1 | 0.75 |
| `--style` | Style exaggeration, 0 to 1 | 0 |
| `--speed` | 1 = normal | 1.0 |
| `--language` | Language code such as `en` or `es` | worked out by ElevenLabs |
| `--seed` | Same seed and settings give a similar result | none |
| `--format` | For example `mp3_44100_192`, `wav_44100`; some need a paid plan | `mp3_44100_128` |
| `--allow-overage` | Go past the monthly credits. **Costs real money**: only if the user asks | off |

`eleven_v4` uses only stability and similarity: style and speed are for older models such as `eleven_multilingual_v2`.

Emotions: with `eleven_v4`, put audio tags in square brackets right before the words they change, like
`[whispers]`, `[laughs]`, `[excited]`. Use few. Models without tag support may read them out loud.

### Script format for `dialogue`

A character's words are a quote with the character's name in braces directly before it. Everything else is the narrator:

```
Anna looked up. {anna}"Who's there?"
Nobody answered. {anna}"[whispers] Hello?"
```

- Every `{name}` needs a `--voice name=VOICE`. Names use letters, digits, `_` and `-`, no spaces.
- A quote without `{name}` is read by the narrator.
- A tag at the start of a line, right before a marked quote, goes to that character. Otherwise put it inside the quote.
- At most 10 different voices. The output is always MP3.
- Over about 1,900 characters the tool sends several parts and joins them with ffmpeg. If ffmpeg is missing it says so
  before spending credits.

## From Python

```python
from eleven import KeyPool, ElevenError

pool = KeyPool()                       # reads keys.txt next to eleven.py
pool.tts("Hello there", out="hi.mp3", voice="VOICE", voice_settings={"stability": 0.3})
pool.dialogue('Hi. {anna}"Hello!"', "scene.mp3", voices={"anna": "VOICE"}, narrator="VOICE")
pool.voices()                          # list of dicts: voice_id, name, category, ...
pool.credits(pool.keys[0])             # dict: plan, used, limit, left, reset, ...
raw, headers, key = pool.request("GET", "/v1/models")
```

`pool.request(method, path, body=None, need_credits=0)` reaches any other ElevenLabs endpoint that takes JSON, with the
same key handling. Look the endpoint up at https://elevenlabs.io/docs/api-reference before using it. Endpoints that need
a file upload are not supported.

Every deliberate error is an `ElevenError`: `NoKeysLeft` (no key could do it), `RequestError` (bad request, fix it),
`AccountBlocked` (stop).

## How it works

1. Keys are read from `keys.txt`, one per line, in the order to try them. `# text` after a key is its name.
2. Before generating, the tool reads the key's credits. A key without enough for the whole text is skipped, so one text
   comes from one generation on one account and the voice doesn't change halfway.
3. A name given with `--voice` is looked up on the account of the key being used.
4. The request is sent, and the answer decides what happens:
   - audio: it is saved;
   - wrong or expired key, no credits, missing permission or voice: next key;
   - busy server or no connection: wait 3 seconds, try once more, then next key;
   - bad request (unknown model, text too long): stop, because every key would get the same answer;
   - account blocked by ElevenLabs: stop. Don't change this to try another key;
   - connection lost after the text was sent: stop, because credits may already be used.

## Errors

| Message | Do this |
|---|---|
| `wrong, expired or deleted key` | The user makes a new key and puts it in `keys.txt` |
| `this is the key's ID` | The user copied the ID; the real key starts with `sk_` and is shown once, on creation |
| `missing a permission` | The user edits the key on the website and allows what the message names |
| `not enough credits` | Shorter text, a cheaper model, or wait for the reset date in `status` |
| `this account has no voices yet` | The user makes a voice on the website (Voice Design works on the free plan) |
| `no voice called` | Run `voices`, use the exact name or ID |
| `could not reach ElevenLabs` | Check the internet connection, proxy or firewall |
| `The connection broke while ElevenLabs was working` | Run `credits` before trying again |
| `Could not write ... The audio is safe here` | Copy it from the path in the message; don't generate again |
| `ElevenLabs has blocked this account` | Stop. The user contacts ElevenLabs support |

## Facts that change (checked 2026-12-26)

- ElevenLabs says all its Default voices stop working after December 31, 2026, and accounts made since March 2026 don't
  have them. Don't rely on old voice IDs from the internet or your memory: run `voices`.
- Voice Library voices don't work through the API on the free plan.
- Current models are at https://elevenlabs.io/docs/overview/models, prices at https://elevenlabs.io/pricing/api.
- Another server region: set `ELEVEN_BASE_URL` (the regional addresses are in the API reference).
