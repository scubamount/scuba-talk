"""The official OpenAI client against the server, with a stand-in for the model."""
import openai
import pytest
from conftest import Voice, tone


@pytest.fixture
def speech(serve):
    port = serve(Voice(lambda text: [tone(0.1)] * 5))
    return openai.OpenAI(api_key="not-used", base_url=f"http://127.0.0.1:{port}/v1", max_retries=0).audio.speech


def test_write_to_file(speech, tmp_path):
    speech.create(model="any", voice="alloy", input="Hello.", response_format="wav").write_to_file(tmp_path / "a.wav")
    assert (tmp_path / "a.wav").read_bytes().startswith(b"RIFF")


def test_streaming_response(speech):
    with speech.with_streaming_response.create(model="any", voice="alloy", input="Hello.", response_format="pcm") as r:
        assert len(b"".join(r.iter_bytes())) == 24000


def test_the_client_shows_the_error_text(speech):
    with pytest.raises(openai.APIStatusError, match="the limit is 4096") as e:
        speech.create(model="any", voice="alloy", input="x" * 4097)
    assert e.value.status_code == 413
