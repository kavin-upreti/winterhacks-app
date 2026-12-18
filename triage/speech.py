"""Read first-aid steps aloud with Amazon Polly.

Credentials come from the normal AWS chain (locally: `aws login`; on a server: its role), never from code.
"""

import os
from functools import cache, lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import NoCredentialsError

VOICE = "Kajal"  # Indian English, female: chosen by the user as the calmest voice
ENGINE = "generative"
MAX_CHARACTERS = 3000  # why: Polly refuses longer texts per request; our steps are far shorter
AUDIO_CACHE_SIZE = 128  # ~40 KB per clip, so at most a few MB of memory
# why: boto3's defaults wait 60 s and retry 3 times, so one hung call could block a page for minutes
CLIENT_CONFIG = Config(connect_timeout=5, read_timeout=15, retries={"max_attempts": 2})


@cache
def polly():
    """One Polly client for the whole app (making a client is slow)."""
    # why: its own Session, because boto3's shared default session isn't safe when two threads create clients at once
    session = boto3.session.Session()
    return session.client("polly", region_name=os.environ.get("AWS_REGION", "ap-southeast-2"), config=CLIENT_CONFIG)


@lru_cache(maxsize=AUDIO_CACHE_SIZE)
def speak(text: str, language: str = "en-IN") -> bytes:
    """Turn text into MP3 audio. The same text is only sent to Polly once.

    Raises ValueError for empty/too-long text; AWS errors (botocore) pass through for the caller to handle.
    """
    if not text.strip():
        raise ValueError("nothing to read")
    if len(text) > MAX_CHARACTERS:
        raise ValueError(f"text is {len(text)} characters; Polly takes at most {MAX_CHARACTERS}")
    try:
        reply = polly().synthesize_speech(
            Text=text, VoiceId=VOICE, Engine=ENGINE, OutputFormat="mp3",
            LanguageCode=language,  # why: Kajal speaks both Indian English and Hindi
        )
    except NoCredentialsError:
        # why: a client made before `aws login` remembers "no credentials" forever; drop it so the next try starts fresh
        polly.cache_clear()
        raise
    # why: `with` closes the network stream even if reading fails halfway
    with reply["AudioStream"] as stream:
        return stream.read()


def steps_text(do: tuple[str, ...], dont: tuple[str, ...], hindi: bool = False) -> str:
    """The words to read: numbered steps, then the don'ts. Placeholders must already be filled in."""
    step_word, dont_word = ("चरण", "यह न करें:") if hindi else ("Step", "Don't:")
    parts = [f"{step_word} {number}. {step}" for number, step in enumerate(do, start=1)]
    if dont:
        parts.append(dont_word)
        parts.extend(dont)
    return " ".join(parts)
