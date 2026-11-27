import importlib.util
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from test_dj_audio_service import SR, _synth_track  # noqa: E402

spec = importlib.util.spec_from_file_location("dj_eval", ROOT / "scripts" / "dj_eval.py")
dj_eval = importlib.util.module_from_spec(spec)
sys.modules["dj_eval"] = dj_eval          # dataclasses look the module up while the class is created
spec.loader.exec_module(dj_eval)


@pytest.fixture(scope="module")
def set_wav(tmp_path_factory) -> Path:
    p = tmp_path_factory.mktemp("eval") / "set.wav"
    sf.write(p, _synth_track(np.random.default_rng(0)), SR)
    return p


def test_eval_hits_synthetic_drop_and_reports_miss(set_wav, tmp_path, capsys):
    truth = tmp_path / "drops.txt"
    truth.write_text("# known drops\n0:45\n\n1:20\n")         # 0:45 is real, 1:20 is not
    out = tmp_path / "snips"
    code = dj_eval.main([str(set_wav), "--truth", str(truth), "--tolerance", "2", "--out", str(out)])
    text = capsys.readouterr().out
    print(text)
    assert code == 0                                            # misses still exit 0
    assert "HIT      00:45" in text and "MISS     01:20" in text
    assert "recall: 0.50" in text and "precision@1 (top 10 requested): 1.00" in text
    assert "bars analysed:" in text and "timing:" in text
    snips = sorted(out.glob("*.mp3"))
    assert [s.name for s in snips] == ["01_drop_0044.mp3"]
    assert snips[0].stat().st_size > 10_000


def test_parse_ts_and_missing_source():
    assert dj_eval.parse_ts("1:02:03") == 3723 and dj_eval.parse_ts("0:45") == 45 and dj_eval.parse_ts("90") == 90
    assert dj_eval.main(["/no/such/file.wav"]) == 2
