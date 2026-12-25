#!/usr/bin/env python3
"""ElevenLabs text to speech from the command line or from Python.

Your API key goes in keys.txt next to this file (the first run creates it), or in the ELEVENLABS_API_KEY
environment variable.

  python eleven.py credits                         credits left
  python eleven.py status                          every key: works or not, plan, credits, reset date
  python eleven.py test                            makes one tiny clip per key (about 2 credits each)
  python eleven.py voices                          voices your account can use, with their IDs
  python eleven.py models                          text-to-speech models, with their length limits
  python eleven.py say "Hello there"               text to speech
  python eleven.py say --file scripts/example_speech.txt --voice "Voice name" --stability 0.3
  python eleven.py dialogue scripts/example_dialogue.txt --narrator "Voice A" --voice anna="Voice B"

Audio is saved in the audio folder as speech_001.mp3, speech_002.mp3 and so on; -o my_name.mp3 picks another place.
Without --voice, the first voice on your account is used.

keys.txt can hold several keys, one per line. They are tried from top to bottom: when a key is wrong, expired or
does not have enough credits for the whole text, the next one is used, so one text always comes from one
generation. If ElevenLabs has blocked an account, the tool stops instead of moving on.

From Python:
  from eleven import KeyPool
  pool = KeyPool()
  pool.tts("Hello there", out="hi.mp3", voice="Voice name or ID")
  raw, headers, key = pool.request("GET", "/v1/models")      # any other ElevenLabs endpoint

Needs Python 3.9 or newer and nothing else. Only `dialogue` scripts over about 1,900 characters also need ffmpeg.
"""
import argparse
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE_URL = os.environ.get("ELEVEN_BASE_URL", "https://api.elevenlabs.io").rstrip("/")
DEFAULT_KEYS_FILE = HERE / "keys.txt"
AUDIO_DIR = HERE / "audio"
KEY_ENV = "ELEVENLABS_API_KEY"
KEYS_PAGE = "https://elevenlabs.io/app/developers/api-keys"
DEFAULT_MODEL = "eleven_v4"
DEFAULT_FORMAT = "mp3_44100_128"
# Sent with every request, so the result does not depend on the sliders saved in an account.
DEFAULT_VOICE_SETTINGS = {"stability": 0.5, "similarity_boost": 0.75, "style": 0.0, "speed": 1.0,
                          "use_speaker_boost": True}
DIALOGUE_LIMIT = 1900  # characters per dialogue request; ElevenLabs advises staying at or below 2,000
DIALOGUE_VOICES = 10  # most different voices ElevenLabs accepts in one dialogue

KEYS_TEMPLATE = f"""# Paste your ElevenLabs API key on the empty line below and save this file.
# Create a key here: {KEYS_PAGE}
# Keep this file private: anyone who has your key can spend your credits.
#
# More than one key? One per line, tried from top to bottom. A name after # is optional:
#   sk_your_key_here   # my account

"""


class ElevenError(Exception):
    """Base class: every error this tool raises on purpose."""


class NoKeysLeft(ElevenError):
    """Every key failed."""


class RequestError(ElevenError):
    """The request itself is wrong (bad text, bad setting): every key would refuse it."""


class AccountBlocked(ElevenError):
    """ElevenLabs blocked this account. The tool stops here on purpose and does not try another key."""


class KeyFailed(ElevenError):
    """This key can't do it; the next one may. dead=True: don't try this key again in this run."""

    def __init__(self, reason, dead=True):
        super().__init__(reason)
        self.dead = dead


@dataclass
class Key:
    secret: str
    index: int
    label: str = ""

    @property
    def name(self):
        tail = "..." + self.secret[-4:]
        return f"key {self.index} ({self.label}, {tail})" if self.label else f"key {self.index} ({tail})"


# ---------------------------------------------------------------- keys

def load_keys(path=DEFAULT_KEYS_FILE):
    """Keys from the file; if it has none, the key in ELEVENLABS_API_KEY. Creates a blank keys.txt the first time."""
    path = Path(path)
    keys = []
    if path.exists():
        for number, line in enumerate(path.read_text(encoding="utf-8-sig", errors="replace").splitlines(), 1):
            secret, _, label = line.partition("#")
            secret = secret.strip().strip("\"'")
            if not secret:
                continue
            if not re.fullmatch(r"[A-Za-z0-9_-]+", secret):
                raise ElevenError(f"Line {number} of {path} is not an API key. Put only the key on the line "
                                  "(it starts with sk_), and a # before any note.")
            keys.append(Key(secret, len(keys) + 1, label.strip()))
    if keys:
        return keys
    secret = os.environ.get(KEY_ENV, "").strip()
    if secret:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", secret):
            raise ElevenError(f"The environment variable {KEY_ENV} does not hold an API key.")
        return [Key(secret, 1, KEY_ENV)]
    if path.exists():
        raise ElevenError(f"There is no API key in {path} yet.\n"
                          f"Create one at {KEYS_PAGE}, paste it into that file, save, and run this again.")
    if path == DEFAULT_KEYS_FILE:
        path.write_text(KEYS_TEMPLATE, encoding="utf-8")
        raise ElevenError(f"First run: I made {path} for your API key.\n"
                          f"Create a key at {KEYS_PAGE}, paste it into that file, save, and run this again.")
    raise ElevenError(f"No keys file: {path}")


# ---------------------------------------------------------------- HTTP

def _json(raw):
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        return {"detail": raw[:300].decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)}


def _http(method, path, secret, body=None, timeout=300):
    """One HTTP call. Returns (status code, raw bytes, headers); raises OSError when ElevenLabs can't be reached."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"xi-api-key": secret, "Accept": "*/*", "User-Agent": "eleven-py/1.0"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(BASE_URL + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)
    except http.client.HTTPException as e:  # the connection broke in the middle of an answer
        raise OSError(f"broken answer: {e!r}") from e


def classify(code, body):
    """Turn an error answer into (kind, reason).

    blocked     ElevenLabs blocked the account     -> stop
    key         this key or account can't do it    -> next key
    permission  the key is limited                 -> next key, but it may still do other calls
    busy        too many requests, server trouble  -> wait, retry once, then next key
    request     the request is wrong               -> stop, every key would refuse it
    """
    detail = body.get("detail", body) if isinstance(body, dict) else body
    if isinstance(detail, dict):
        tags = " ".join(str(detail.get(k) or "") for k in ("type", "code", "status")).lower()
        message = str(detail.get("message") or "")
    else:
        tags, message = "", str(detail or "")
    text = f"{tags} {message}".lower()
    said = (message or tags or f"HTTP {code}").strip()[:300]

    def has(*words):
        return any(w in text for w in words)

    if has("unusual_activity", "unusual activity", "suspended", "banned"):
        return "blocked", said
    if has("api_key_id_used"):
        return "key", "this is the key's ID, not the key itself (a real key starts with sk_)"
    if has("permission"):
        return "permission", f"this key is missing a permission ({said})"
    if has("voice_not_found"):
        return "key", "this account does not have that voice"
    if has("invalid_api_key", "invalid api key"):
        return "key", "wrong, expired or deleted key"
    if has("quota_exceeded", "insufficient_credits", "insufficient credits"):
        return "key", f"out of credits ({said})"
    if code == 429 or code >= 500 or has("too_many_concurrent", "system_busy", "rate_limit"):
        return "busy", said
    if code in (401, 402, 403) or has("upgrade", "your plan", "subscription"):
        return "key", said
    return "request", f"HTTP {code}: {said}"


# ---------------------------------------------------------------- small helpers

def credit_cost(text, model):
    """Estimate: 1 credit a character, half for the fast models. Some library voices cost more."""
    rate = 0.5 if any(w in model for w in ("flash", "turbo", "conversational")) else 1.0
    return max(1, int(len(text) * rate + 0.999))


def next_name(stem, ext="mp3"):
    """audio/stem_001.mp3 with the first number that is free, so a new take never replaces an old one."""
    number = 1
    while (AUDIO_DIR / f"{stem}_{number:03}.{ext}").exists():
        number += 1
    return AUDIO_DIR / f"{stem}_{number:03}.{ext}"


def _prepare(out):
    """Make the output folder before credits are spent."""
    out = Path(out)
    if out.is_dir():
        raise ElevenError(f"{out} is a folder; give a file name, for example {out / 'voice.mp3'}")
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def _save(out, raw):
    """Write paid audio. If the file can't be written (open in a player, read-only), keep it somewhere else."""
    try:
        Path(out).write_bytes(raw)
    except OSError as e:
        spare = Path(tempfile.mkdtemp(prefix="eleven_")) / Path(out).name
        spare.write_bytes(raw)
        raise ElevenError(f"Could not write {out} ({e}). The audio is safe here: {spare}") from e


def split_text(text, limit):
    """Cut text into pieces of at most `limit` characters, at a line end, else a sentence end, else a space."""
    pieces = []
    text = text.strip()
    while len(text) > limit:
        window = text[:limit]
        cut = window.rfind("\n")
        if cut <= 0:
            ends = [m.end() for m in re.finditer(r"[.!?…][\"')\]]*\s", window)]
            cut = ends[-1] if ends else window.rfind(" ")
        if cut <= 0:
            cut = limit
        pieces.append(text[:cut].strip())
        text = text[cut:].strip()
    return pieces + ([text] if text else [])


def parse_dialogue(script, characters=()):
    """Split a script into [(speaker, text), ...]. Everything is "narrator" except quotes marked {name}"...".

    A tag right before a marked quote at the start of a line, like  [laughs] {anna}"Stop it!"  goes to that character.
    """
    script = script.replace("\u201c", '"').replace("\u201d", '"')
    turns = []

    def add(who, text):
        text = text.strip()
        if not text:
            return
        if turns and turns[-1][0] == who:  # fewer, longer turns read more naturally
            turns[-1] = (who, turns[-1][1] + "\n" + text)
        else:
            turns.append((who, text))

    known = {c.lower() for c in characters}
    for line in filter(None, (raw.strip() for raw in script.splitlines())):
        lead, pos = "", 0
        m = re.match(r"((?:\[[^\]]+\]\s*)+)(?=\{[\w-]+\}\")", line)
        if m:
            lead, pos = m.group(1), m.end()
        for q in re.finditer(r"\{([\w-]+)\}\"([^\"]*)\"", line):
            add("narrator", line[pos:q.start()])
            who = q.group(1).lower()
            if who not in known:
                raise ElevenError(f"No voice given for {{{who}}}. Add: --voice {who}=\"VOICE NAME\"")
            add(who, lead + q.group(2))
            lead, pos = "", q.end()
        add("narrator", line[pos:])
    for who, text in turns:
        bad = re.search(r"\{[\w-]+\}", text)
        if bad:
            raise ElevenError(f"{bad.group(0)} must be right before a quote, like {bad.group(0)}\"Hello.\"")
    return turns


# ---------------------------------------------------------------- the client

class KeyPool:
    """All calls go through here. log: function that gets progress messages (default: print to stderr)."""

    def __init__(self, keys_file=DEFAULT_KEYS_FILE, keys=None, log=None, check_credits=True, allow_overage=False):
        self.keys = [Key(s, i + 1) for i, s in enumerate(keys)] if keys is not None else load_keys(keys_file)
        self.log = log if log is not None else (lambda msg: print(msg, file=sys.stderr))
        self.check_credits = check_credits
        self.allow_overage = allow_overage
        self.dead = {}  # key index -> reason, remembered for this run
        self.last_key = None  # the key that did the last call
        self.last_credits = None  # its credits before that call, if they could be read
        self.last_voice = None  # name of the voice tts() used
        self._voices = {}  # key index -> voice list

    # -- one key

    def _call(self, key, method, path, body=None, timeout=300):
        """One API call with one key. A busy server gets one more try. Returns (raw bytes, headers)."""
        for attempt in (1, 2):
            try:
                code, raw, headers = _http(method, path, key.secret, body, timeout)
            except OSError as e:
                if method != "GET" and not isinstance(e, urllib.error.URLError):
                    # The request was already sent, so it may have been charged: never send it twice on our own.
                    raise ElevenError(f"The connection broke while ElevenLabs was working ({e}). This may have used "
                                      "credits: check them before trying again.") from e
                kind, reason = "busy", f"could not reach ElevenLabs ({e})"
            else:
                if 200 <= code < 300:
                    return raw, headers
                kind, reason = classify(code, _json(raw))
            if kind != "busy":
                break
            if attempt == 1:
                self.log(f"{key.name}: {reason} - retrying in 3 s")
                time.sleep(3)
        if kind == "blocked":
            raise AccountBlocked(f"ElevenLabs has blocked this account ({reason})")
        if kind == "request":
            raise RequestError(f"ElevenLabs refused the request ({reason}).")
        raise KeyFailed(reason, dead=kind == "key")

    def credits(self, key):
        """Plan and credits of one key: {plan, status, used, limit, left, reset, overage}."""
        raw, _ = self._call(key, "GET", "/v1/user/subscription", timeout=30)
        body = _json(raw)
        used, limit = int(body.get("character_count") or 0), int(body.get("character_limit") or 0)
        return {"plan": body.get("tier"), "status": body.get("status"), "used": used, "limit": limit,
                "left": max(0, limit - used), "reset": body.get("next_character_count_reset_unix"),
                "overage": bool(body.get("can_extend_character_limit")
                                and body.get("allowed_to_extend_character_limit"))}

    def voices(self, key=None):
        """Every voice the account can use: [{voice_id, name, category, ...}, ...]."""
        if key is None:
            return self._first_key(self.voices)
        if key.index not in self._voices:
            found, token = {}, None
            while True:
                query = {"page_size": 100, "include_total_count": "false"}
                if token:
                    query["next_page_token"] = token
                raw, _ = self._call(key, "GET", "/v2/voices?" + urllib.parse.urlencode(query), timeout=60)
                body = _json(raw)
                found.update((v["voice_id"], v) for v in body.get("voices", []))
                token = body.get("next_page_token")
                if not body.get("has_more") or not token:
                    break
            self._voices[key.index] = list(found.values())
        return self._voices[key.index]

    def find_voice(self, voice, key):
        """(voice ID, name) for a voice ID, a full name or the start of a name; None = the account's first voice."""
        if voice and re.fullmatch(r"[A-Za-z0-9]{20}", voice):
            return voice, voice
        voices = self.voices(key)
        if not voice:
            if not voices:
                raise KeyFailed("this account has no voices yet. Make one on the ElevenLabs website (Voices), "
                                "or give a voice ID with --voice", dead=False)
            # "premade" = ElevenLabs' old default voices, which it is retiring: prefer the account's own.
            pick = next((v for v in voices if v.get("category") != "premade"), voices[0])
            return pick["voice_id"], pick.get("name", "")
        wanted = voice.lower()
        for match in (str.__eq__, str.startswith):
            for v in voices:
                if match(v.get("name", "").lower(), wanted):
                    return v["voice_id"], v["name"]
        raise KeyFailed(f"no voice called {voice!r} on this account (python eleven.py voices lists them)", dead=False)

    # -- all keys, in order

    def _first_key(self, job, need_credits=0):
        """Run job(key) with the first key that can do it."""
        problems = []

        def skip(key, reason):
            problems.append(f"{key.name}: {reason}")
            if key is not self.keys[-1]:
                self.log(f"{key.name}: {reason} -> trying the next key")

        for key in self.keys:
            if key.index in self.dead:
                problems.append(f"{key.name}: {self.dead[key.index]}")
                continue
            before = None
            try:
                if need_credits and self.check_credits:
                    try:
                        before = self.credits(key)
                    except KeyFailed as e:
                        if e.dead:
                            raise
                        # Credits can't be read (limited key, or a hiccup): just try the call.
                if before and before["left"] < need_credits and not (self.allow_overage and before["overage"]):
                    raise KeyFailed(f"not enough credits ({before['left']:,} left, this needs about "
                                    f"{need_credits:,})")
                result = job(key)
            except KeyFailed as e:
                if e.dead:
                    self.dead[key.index] = str(e)
                skip(key, e)
                continue
            except AccountBlocked as e:
                raise AccountBlocked(f"{key.name}: {e}\nStopped here on purpose, no other key was tried. Contact "
                                     "ElevenLabs support about this account.") from e
            self.last_key, self.last_credits = key, before
            return result
        raise NoKeysLeft("No key worked:\n  " + "\n  ".join(problems))

    def request(self, method, path, body=None, need_credits=0, timeout=300):
        """Any ElevenLabs endpoint. body: dict sent as JSON. Returns (raw bytes, headers, key used)."""
        raw, headers = self._first_key(lambda key: self._call(key, method, path, body, timeout), need_credits)
        return raw, headers, self.last_key

    def tts(self, text, out=None, voice=None, model=DEFAULT_MODEL, output_format=DEFAULT_FORMAT,
            voice_settings=None, seed=None, language_code=None):
        """Text to speech. Returns the audio bytes, and writes them to `out` if given."""
        if out:
            out = _prepare(out)
        body = {"text": text, "model_id": model, "voice_settings": {**DEFAULT_VOICE_SETTINGS, **(voice_settings or {})}}
        if seed is not None:
            body["seed"] = seed
        if language_code:
            body["language_code"] = language_code
        query = urllib.parse.urlencode({"output_format": output_format})

        def job(key):
            voice_id, self.last_voice = self.find_voice(voice, key)
            return self._call(key, "POST", f"/v1/text-to-speech/{urllib.parse.quote(voice_id)}?{query}", body)[0]

        raw = self._first_key(job, credit_cost(text, model))
        if out:
            _save(out, raw)
        return raw

    def dialogue(self, script, out, voices=None, narrator=None, model=DEFAULT_MODEL, stability=0.5):
        """Several voices in one MP3. voices: {"anna": "voice name or ID"}; see parse_dialogue for the script format.

        Long scripts are sent in parts, all with the same key, each part told what came before so the voices stay
        the same. Joining the parts needs ffmpeg. Returns the number of parts.
        """
        out = _prepare(out)
        if out.suffix.lower() != ".mp3":
            raise ElevenError("dialogue writes MP3: give an output name that ends in .mp3")
        voices = {name.lower(): voice for name, voice in (voices or {}).items()}
        turns = [(who, piece) for who, text in parse_dialogue(script, voices)
                 for piece in split_text(text, DIALOGUE_LIMIT)]
        if not turns:
            raise ElevenError("The script is empty.")
        speakers = {who for who, _ in turns}
        if len(speakers) > DIALOGUE_VOICES:
            raise ElevenError(f"{len(speakers)} different voices; ElevenLabs allows {DIALOGUE_VOICES}.")

        parts, size = [[]], 0  # cut into parts between turns
        for who, text in turns:
            if parts[-1] and size + len(text) > DIALOGUE_LIMIT:
                parts.append([])
                size = 0
            parts[-1].append((who, text))
            size += len(text)
        if len(parts) > 1 and not shutil.which("ffmpeg"):
            raise ElevenError(f"This script needs {len(parts)} parts, and joining them needs ffmpeg "
                              "(https://ffmpeg.org/download.html). Install it, or use a script under "
                              f"{DIALOGUE_LIMIT:,} characters. No credits were used.")

        tmp = Path(tempfile.mkdtemp(prefix="eleven_"))
        files = []

        def job(key):
            ids = {who: self.find_voice(narrator if who == "narrator" else voices[who], key)[0] for who in speakers}
            previous = []
            for number, part in enumerate(parts, 1):
                body = {"inputs": [{"text": text, "voice_id": ids[who]} for who, text in part], "model_id": model,
                        "settings": {"stability": stability}}
                if previous:
                    body["previous_request_ids"] = previous[-3:]
                try:
                    raw, headers = self._call(key, "POST", f"/v1/text-to-dialogue?output_format={DEFAULT_FORMAT}", body)
                except ElevenError as e:
                    if not files:
                        raise
                    raise ElevenError(f"Part {number} of {len(parts)} failed: {e}\n"
                                      f"The parts made so far are in {tmp}") from e
                file = tmp / f"part{number}.mp3"
                file.write_bytes(raw)
                files.append(file)
                request_id = {k.lower(): v for k, v in headers.items()}.get("request-id")
                if request_id:
                    previous.append(request_id)
                if len(parts) > 1:
                    self.log(f"part {number} of {len(parts)} done")

        self._first_key(job, credit_cost("".join(text for _, text in turns), model))
        if len(files) == 1:
            _save(out, files[0].read_bytes())
        else:
            listing = tmp / "list.txt"
            listing.write_text("".join(f"file '{f.name}'\n" for f in files), encoding="utf-8")
            # Re-encoded while joining: a plain copy leaves broken timestamps at the joins.
            done = subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-i", str(listing), "-c:a",
                                   "libmp3lame", "-b:a", "192k", str(out)], capture_output=True, text=True)
            if done.returncode:
                raise ElevenError(f"ffmpeg could not join the parts: {done.stderr.strip()[:300]}\nThey are in {tmp}")
        shutil.rmtree(tmp, ignore_errors=True)
        return len(parts)


# ---------------------------------------------------------------- command line

def _date(unix):
    return datetime.fromtimestamp(unix).strftime("%Y-%m-%d") if unix else "?"


def _read(path):
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except OSError as e:
        raise ElevenError(f"Can't read {path}: {e.strerror}") from e
    except UnicodeDecodeError as e:
        raise ElevenError(f"{path} is not a UTF-8 text file. Save it as UTF-8 and try again.") from e
    if not text.strip():
        raise ElevenError(f"{path} is empty.")
    return text.strip()


def cmd_status(pool):
    working = total = 0
    for key in pool.keys:
        try:
            c = pool.credits(key)
        except ElevenError as e:
            print(f"{key.name}: NOT WORKING - {e}")
            continue
        working += c["left"] > 0
        total += c["left"]
        print(f"{key.name}: {'OK' if c['left'] else 'OUT OF CREDITS'} - {c['plan']} plan, {c['left']:,} of "
              f"{c['limit']:,} credits left, resets {_date(c['reset'])}"
              + (", usage-based billing on" if c["overage"] else ""))
    print(f"\n{working} of {len(pool.keys)} keys can generate right now, {total:,} credits left.")
    print("(ElevenLabs updates these numbers a few minutes after a generation.)")
    return 0 if working else 1


def cmd_credits(pool):
    rows, total, errors = [], 0, []
    for key in pool.keys:
        name = key.label or f"Key {key.index}"
        try:
            left = pool.credits(key)["left"]
        except ElevenError as e:
            rows.append((name, "not working"))
            errors.append(f"  {name}: {e}")
        else:
            total += left
            rows.append((name, f"{left:,}"))
    if len(rows) > 1:
        rows.append(("Total", f"{total:,}"))
    width = max(len(name) for name, _ in rows)
    print("\n  ElevenLabs credits left\n")
    for name, value in rows:
        print(f"  {name:<{width}}   {value:>12}")
    print("\n" + "\n".join(errors) + ("\n" if errors else ""))
    return 1 if len(errors) == len(pool.keys) else 0


def cmd_test(pool, text="Hi.", model="eleven_flash_v2_5"):
    """Every key on its own (no switching): one tiny clip."""
    good = 0
    for key in pool.keys:
        try:
            voice_id, name = pool.find_voice(None, key)
            raw, _ = pool._call(key, "POST", f"/v1/text-to-speech/{voice_id}?output_format=mp3_22050_32",
                                {"text": text, "model_id": model}, timeout=60)
        except ElevenError as e:
            print(f"{key.name}: FAIL - {e}")
            continue
        good += 1
        print(f"{key.name}: OK - made a {len(raw):,}-byte clip with the voice {name}")
    print(f"\n{good} of {len(pool.keys)} keys can make speech.")
    return 0 if good else 1


def cmd_voices(pool):
    for v in pool.voices():
        print(f"{v['voice_id']}  {v.get('name')}  [{v.get('category')}]")
    print(f"(read with {pool.last_key.name})", file=sys.stderr)
    return 0


def cmd_models(pool):
    for m in _json(pool.request("GET", "/v1/models")[0]):
        if m.get("can_do_text_to_speech"):
            limit = m.get("maximum_text_length_per_request")
            print(f"{m.get('model_id'):<28} {m.get('name')}" + (f"  (up to {limit:,} characters)" if limit else ""))
    return 0


def _saved(pool, out, length, model, extra=""):
    msg = f"Saved {out} with {pool.last_key.name}{extra}, {length:,} characters"
    if pool.last_credits:
        msg += f", about {max(0, pool.last_credits['left'] - credit_cost('x' * length, model)):,} credits left"
    print(msg)
    return 0


def cmd_say(pool, a):
    text = _read(a.file) if a.file else a.text.strip()
    settings = {k: v for k, v in (("stability", a.stability), ("similarity_boost", a.similarity), ("style", a.style),
                                  ("speed", a.speed)) if v is not None}
    out = a.out or next_name("speech", a.format.split("_")[0])
    pool.tts(text, out=out, voice=a.voice, model=a.model, output_format=a.format, voice_settings=settings,
             seed=a.seed, language_code=a.language)
    return _saved(pool, out, len(text), a.model, f", voice {pool.last_voice}")


def cmd_dialogue(pool, a):
    script = _read(a.script)
    voices = {}
    for pair in a.voice:
        name, equals, voice = pair.partition("=")
        if not (equals and name.strip() and voice.strip()):
            raise ElevenError(f"--voice {pair!r}: write it as character=\"Voice name\"")
        voices[name.strip()] = voice.strip()
    out = a.out or next_name("dialogue")
    pool.dialogue(script, out, voices, a.narrator, a.model, a.stability)
    return _saved(pool, out, sum(len(text) for _, text in parse_dialogue(script, voices)), a.model)


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):  # voice names can hold characters an old console can't show
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding=None if stream.isatty() else "utf-8", errors="replace")

    p = argparse.ArgumentParser(description="ElevenLabs text to speech. Your key goes in keys.txt.")
    p.add_argument("--keys", default=str(DEFAULT_KEYS_FILE), help="keys file (default: keys.txt next to eleven.py)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("credits", help="credits left (free)")
    sub.add_parser("status", help="check every key: plan, credits, reset date (free)")
    sub.add_parser("test", help="make one tiny clip with every key (about 2 credits each)")
    sub.add_parser("voices", help="list your voices (free)")
    sub.add_parser("models", help="list the text-to-speech models (free)")

    s = sub.add_parser("say", help="text to speech")
    given = s.add_mutually_exclusive_group(required=True)
    given.add_argument("text", nargs="?", help="the text (or use --file)")
    given.add_argument("--file", help="read the text from this UTF-8 file")
    s.add_argument("-o", "--out", help="output file, overwritten if it exists (default: the next free audio/speech_001.mp3)")
    s.add_argument("--voice", help="voice name or ID (default: the first voice on your account)")
    s.add_argument("--format", default=DEFAULT_FORMAT, help="e.g. mp3_44100_128, mp3_44100_192, wav_44100")
    s.add_argument("--stability", type=float, help="0 = most expressive ... 1 = most even (default 0.5)")
    s.add_argument("--similarity", type=float, help="0-1 (default 0.75)")
    s.add_argument("--style", type=float, help="0-1 (default 0)")
    s.add_argument("--speed", type=float, help="default 1.0")
    s.add_argument("--language", help="language code such as en or es (default: ElevenLabs works it out)")
    s.add_argument("--seed", type=int, help="same seed and settings = a similar result")

    d = sub.add_parser("dialogue", help="several voices in one MP3")
    d.add_argument("script", help='UTF-8 text file; mark a character\'s line like {anna}"Hello."')
    d.add_argument("-o", "--out", help="output .mp3, overwritten if it exists (default: the next free audio/dialogue_001.mp3)")
    d.add_argument("--voice", action="append", default=[], metavar="CHARACTER=VOICE", help="repeat for each character")
    d.add_argument("--narrator", help="voice of everything else (default: the first voice on your account)")
    d.add_argument("--stability", type=float, default=0.5)

    for cmd in (s, d):
        cmd.add_argument("--model", default=DEFAULT_MODEL, help=f"default {DEFAULT_MODEL}")
        cmd.add_argument("--allow-overage", action="store_true",
                         help="go past the monthly credits if the account has usage-based billing on (costs money)")
    a = p.parse_args(argv)
    if a.cmd == "say" and not a.file and not a.text.strip():
        p.error("the text is empty")

    try:
        pool = KeyPool(a.keys, allow_overage=getattr(a, "allow_overage", False))
        if a.cmd in ("say", "dialogue"):
            return {"say": cmd_say, "dialogue": cmd_dialogue}[a.cmd](pool, a)
        return {"credits": cmd_credits, "status": cmd_status, "test": cmd_test, "voices": cmd_voices,
                "models": cmd_models}[a.cmd](pool)
    except (ElevenError, OSError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
