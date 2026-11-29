"""Check native voice selection, compatibility gates, and eSpeak fallback.

Mocks keep automated tests independent of installed voices and SuperCollider.
"""

from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from gaiascapes_host import announcements, macos_say
from gaiascapes_host.config import AppConfig
from test_announcements import wav_bytes


@pytest.mark.parametrize(("system", "synthesizer"), [
    ("Darwin", "macos-say"), ("Linux", "auto"), ("Windows", "auto"),
])
def test_synthesizer_default_respects_platform_and_saved_choice(tmp_path, monkeypatch, system, synthesizer):
    """Apply the host default when there is no saved synthesizer choice."""
    monkeypatch.setattr("gaiascapes_host.config.platform.system", lambda: system)
    config_path = tmp_path / "config.json"
    assert AppConfig.load(config_path).announcement_synthesizer == synthesizer
    config_path.write_text('{"config_revision": 8}', encoding="utf-8")
    assert AppConfig.load(config_path).announcement_synthesizer == synthesizer
    config_path.write_text('{"config_revision": 8, "announcement_synthesizer": "espeak-ng"}',
                           encoding="utf-8")
    assert AppConfig.load(config_path).announcement_synthesizer == "espeak-ng"


@pytest.mark.parametrize('system,version', [('Linux', '26.0'), ('Darwin', '10.10.5'),
                                           ('Darwin', ''), ('Darwin', 'invalid')])
def test_unsupported_platforms_skip_say(monkeypatch, system, version):
    monkeypatch.setattr(macos_say.platform, 'system', lambda: system)
    monkeypatch.setattr(macos_say.platform, 'mac_ver', lambda: (version, (), ''))
    assert macos_say.say_quark_paths() is None


def test_native_voice_requires_matching_dialect_and_variant(monkeypatch):
    monkeypatch.setattr(macos_say.subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(
        stdout=('Samantha (Inglés (EE. UU.)) en_US # Hello\n'
                'Samantha (Inglés (RU)) en_GB # Hello\n'
                'Daniel (Inglés (RU)) en_GB # Hello\n'
                'Lesya uk_UA # Hello\n')))
    assert macos_say.native_voice('en-us', 'female') == 'Samantha'
    assert macos_say.native_voice('en-us', 'male') is None
    assert macos_say.native_voice('en-gb', 'default') == 'Daniel'
    assert macos_say.native_voice('uk', 'female') == 'Lesya'
    assert macos_say.native_voice('fr-ch', 'default') is None


def test_native_dialect_availability_reports_variant_and_viewing_locale(tmp_path, monkeypatch):
    """Use a single inventory of installed voices for all dialect markings."""
    from fastapi.testclient import TestClient
    from gaiascapes_host.app import create_app

    checks = []

    def list_voices(command, **kwargs):
        checks.append(command)
        return SimpleNamespace(stdout="Samantha (English) en_US # Hello\nDaniel en_GB # Hello\n")

    monkeypatch.setattr(macos_say.subprocess, "run", list_voices)
    monkeypatch.setattr(macos_say, "macos_say_available", lambda: True)
    client = TestClient(create_app(tmp_path, auto_capture=False))
    url = "/api/settings/macos-say-dialects"
    result = client.get(url, headers={"Accept-Language": "en-GB"})
    assert result.headers["Cache-Control"] == "no-store"
    assert result.json() == {
        "default": ["en-us", "en-gb", "interface"],
        "female": ["en-us"],
        "male": ["en-gb", "interface"],
    }
    assert checks == [[str(macos_say.SAY_EXECUTABLE), "-v", "?"]]

    monkeypatch.setattr(macos_say, "macos_say_available", lambda: False)
    assert client.get(url).json() == {}
    assert len(checks) == 1


@pytest.mark.parametrize('failure', [False, True, 'invalid'])
def test_native_success_and_failure_fallback(tmp_path, monkeypatch, failure):
    monkeypatch.setattr(announcements, 'macos_say_available', lambda: True)
    monkeypatch.setattr(announcements, 'espeak_executable', lambda: '/fake/espeak-ng')
    calls = []
    def native(text, voice, variant, directory, output):
        calls.append('say')
        if failure is True:
            raise RuntimeError('native failed')
        output.write_bytes(b'invalid' if failure else wav_bytes())
    def espeak(command, **kwargs):
        calls.append('espeak')
        from pathlib import Path
        Path(command[command.index('-w') + 1]).write_bytes(wav_bytes())
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(announcements, 'render_macos_say', native)
    monkeypatch.setattr(announcements.subprocess, 'run', espeak)
    renderer = announcements.AnnouncementRenderer(tmp_path)
    assert renderer.render('Bird', 'en-us') == wav_bytes()
    assert calls == (['say', 'espeak'] if failure else ['say'])
    assert bool(renderer.last_fallback) == bool(failure)
    assert renderer.last_backend == ('eSpeak NG' if failure else 'macOS say')
    calls.clear()
    assert renderer.render('Bird', 'en-us', synthesizer='espeak-ng') == wav_bytes()
    assert calls == ['espeak']
    assert renderer.last_fallback == ''


def test_macos_say_writes_wav_without_shell_or_rate_override(tmp_path, monkeypatch):
    monkeypatch.setattr(macos_say, 'native_voice', lambda *args: 'Samantha')
    text = 'Bird "$HOME" `whoami` $(id)'
    output = tmp_path / 'audio.wav'

    def run(command, **kwargs):
        source = tmp_path / 'text.txt'
        assert source.read_text(encoding="utf-8") == text
        assert command == [str(Path('/usr/bin/say')), '-v', 'Samantha', '--file-format=WAVE',
                           '--data-format=LEI16', '-f', str(source), '-o', str(output)]
        assert kwargs['timeout'] == 15
        output.write_bytes(wav_bytes())
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(macos_say.subprocess, 'run', run)
    macos_say.render_macos_say(text, 'en-us', 'default', tmp_path, output)
    assert output.read_bytes() == wav_bytes()


def test_worker_isolation_and_text_file(tmp_path, monkeypatch):
    monkeypatch.setattr(macos_say, 'say_quark_paths', lambda: (tmp_path/'sclang', tmp_path/'lib', tmp_path/'quark'))
    monkeypatch.setattr(macos_say, 'native_voice', lambda *args: 'Samantha')
    output = tmp_path/'audio.wav'
    text = 'Bird "$HOME" `whoami` $(id)'
    def start(command, **kwargs):
        assert kwargs['start_new_session'] is True
        assert kwargs['env']['XDG_DATA_HOME'] == str(tmp_path/'say-worker')
        assert kwargs['env']['XDG_CONFIG_HOME'] == str(tmp_path/'say-worker')
        assert text not in command
        assert (tmp_path/'say-worker/text.txt').read_text() == text
        assert '-a' in command and command[command.index('-u') + 1] == '0'
        output.write_bytes(wav_bytes())
        return SimpleNamespace(returncode=0, communicate=lambda timeout: (b'', b''))
    monkeypatch.setattr(macos_say.subprocess, 'Popen', start)
    macos_say.render_say(text, 'en-us', 'female', tmp_path, output)
    assert output.read_bytes() == wav_bytes()


def test_say_works_without_espeak_and_reports_native_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(announcements, 'say_quark_paths', lambda: ('sclang', 'library', 'quark'))
    monkeypatch.setattr(announcements, 'espeak_executable', lambda: None)
    def native(text, voice, variant, directory, output):
        output.write_bytes(wav_bytes())
    monkeypatch.setattr(announcements, 'render_say', native)
    renderer = announcements.AnnouncementRenderer(tmp_path)
    assert renderer.render('Bird', 'en-us', synthesizer='say') == wav_bytes()
    assert renderer.last_backend == 'Say quark'
    def failed(*args):
        raise RuntimeError('No installed Say voice matches the dialect and variant')
    monkeypatch.setattr(announcements, 'render_say', failed)
    with pytest.raises(RuntimeError, match='No installed Say voice') as error:
        renderer.render('Frog', 'en-us', synthesizer='say')
    assert 'Install eSpeak NG' not in str(error.value)


@pytest.mark.parametrize('synthesizer', ['auto', 'macos-say', 'say', 'espeak-ng'])
def test_macos_settings_explain_missing_engine_when_enabling(tmp_path, monkeypatch, synthesizer):
    from fastapi.testclient import TestClient
    from gaiascapes_host.app import create_app
    monkeypatch.setattr(announcements.platform, 'system', lambda: 'Darwin')
    monkeypatch.setattr('gaiascapes_host.app.espeak_executable', lambda: None)
    monkeypatch.setattr(announcements, 'say_quark_paths', lambda: None)
    monkeypatch.setattr(announcements, 'macos_say_available', lambda: False)
    client = TestClient(create_app(tmp_path, auto_capture=False))
    assert client.put('/api/settings/audio', json={
        'announcements_enabled': False, 'announcement_synthesizer': synthesizer,
    }).status_code == 200
    response = client.put('/api/settings/audio', json={'announcements_enabled': True})
    assert response.status_code == 503
    expected = {
        'say': 'Say announcements require SuperCollider',
        'espeak-ng': 'Install eSpeak NG',
    }.get(synthesizer, 'The built-in say command is unavailable')
    assert expected in response.json()['detail']
    assert expected not in client.get('/').text
    if synthesizer == 'say':
        monkeypatch.setattr(announcements, 'say_quark_paths', lambda: ('sclang', 'library', 'quark'))
    else:
        monkeypatch.setattr(announcements, 'macos_say_available', lambda: True)
    response = client.put('/api/settings/audio', json={'announcements_enabled': True})
    assert response.status_code == (503 if synthesizer == 'espeak-ng' else 200)
