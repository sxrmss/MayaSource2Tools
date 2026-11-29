"""Updater: version compare, GitHub release parsing, download checksum, safe install with rollback."""
import hashlib
import io
import json
import os
import zipfile
from urllib.error import HTTPError

import pytest

from source2_tools.pipeline import updater


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _opener(routes):
    def op(req, timeout=None):
        body = routes[req.full_url]
        if isinstance(body, Exception):
            raise body
        return _Resp(body if isinstance(body, bytes) else json.dumps(body).encode())
    return op


API = "https://api.github.com/repos/%s/releases/latest" % updater.GITHUB_REPO
ZIP_URL = "https://github.com/x/releases/download/v0.2.0/Source2Tools_Maya_v0.2.0.zip"


def _release(tag="v0.2.0", digest="", assets=None):
    return {"tag_name": tag, "body": "New stuff", "html_url": "https://github.com/x/releases/tag/" + tag,
            "assets": assets if assets is not None else [
                {"name": "notes.txt", "browser_download_url": "nope", "size": 1},
                {"name": "Source2Tools_Maya_v0.2.0.zip", "browser_download_url": ZIP_URL, "size": 3,
                 "digest": digest}]}


def test_versions():
    assert updater.parse_version("v0.10.2-beta") == (0, 10, 2)
    assert updater.is_newer("0.10.0", "0.9.9")
    assert updater.is_newer("v0.2", "0.1.9")
    assert not updater.is_newer("0.1.0", "0.1")
    assert not updater.is_newer("0.1.0", "0.2.0")
    assert not updater.is_newer("nightly", "0.1.0")


def test_latest_release_picks_the_plugin_zip():
    rel = updater.latest_release(opener=_opener({API: _release(digest="sha256:ABC")}))
    assert rel["version"] == "0.2.0" and rel["asset_url"] == ZIP_URL and rel["sha256"] == "abc"
    assert updater.check("0.1.0", opener=_opener({API: _release()}))["tag"] == "v0.2.0"
    assert updater.check("0.2.0", opener=_opener({API: _release()})) is None


def test_no_release_or_no_zip_is_not_an_error():
    assert updater.latest_release(opener=_opener({API: HTTPError(API, 404, "nf", {}, None)})) is None
    assert updater.latest_release(opener=_opener({API: _release(assets=[])})) is None


def test_network_errors_become_update_errors():
    with pytest.raises(updater.UpdateError):
        updater.latest_release(opener=_opener({API: OSError("offline")}))
    with pytest.raises(updater.UpdateError):
        updater.latest_release(opener=_opener({API: HTTPError(API, 403, "rate", {}, None)}))


def test_download_verifies_checksum(tmp_path):
    data = b"zip"
    good = dict(asset_name="a.zip", asset_url=ZIP_URL, size=3, sha256=hashlib.sha256(data).hexdigest())
    seen = []
    p = updater.download(good, str(tmp_path), progress=seen.append, opener=_opener({ZIP_URL: data}))
    assert open(p, "rb").read() == data and seen[-1] == 1.0
    bad = dict(good, sha256="0" * 64)
    with pytest.raises(updater.UpdateError):
        updater.download(bad, str(tmp_path), opener=_opener({ZIP_URL: data}))
    assert not os.path.exists(p)


# --------------------------------------------------------------------------- installing
def _module(root, version, extra=()):
    files = {"plug-ins/source2_tools_plugin.py": "# plugin %s" % version,
             "scripts/source2_tools/__init__.py": '__version__ = "%s"\n' % version}
    files.update({f: version for f in extra})
    for rel, text in files.items():
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)


def _release_zip(path, version, extra=(), evil=False):
    top = "Source2Tools_Maya_v%s/" % version
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(top + "README.md", "readme " + version)
        z.writestr(top + "images/shot.png", "png")
        z.writestr(top + "source2_tools/plug-ins/source2_tools_plugin.py", "# plugin " + version)
        z.writestr(top + "source2_tools/scripts/source2_tools/__init__.py", '__version__ = "%s"\n' % version)
        for f in extra:
            z.writestr(top + "source2_tools/" + f, version)
        if evil:
            z.writestr("../escape.txt", "x")
    return str(path)


def _install(tmp_path):
    folder = tmp_path / "Source2Tools_Maya_v0.1.0"
    mod = folder / "source2_tools"
    _module(str(mod), "0.1.0", extra=["scripts/source2_tools/old_only.py", "icons/a.png"])
    os.makedirs(str(mod / "scripts" / "source2_tools" / "__pycache__"))
    (folder / "README.md").write_text("readme 0.1.0")
    return str(mod)


def test_apply_update_replaces_module_files(tmp_path):
    mod = _install(tmp_path)
    z = _release_zip(tmp_path / "u.zip", "0.2.0", extra=["icons/a.png", "scripts/source2_tools/new.py"])
    assert updater.apply_update(z, mod) == "0.2.0"
    assert updater.module_version(mod) == "0.2.0"
    assert os.path.isfile(os.path.join(mod, "scripts", "source2_tools", "new.py"))
    assert not os.path.exists(os.path.join(mod, "scripts", "source2_tools", "old_only.py"))
    assert not os.path.exists(os.path.join(mod, "scripts", "source2_tools", "__pycache__"))
    assert open(os.path.join(mod, "icons", "a.png")).read() == "0.2.0"
    folder = os.path.dirname(mod)
    assert open(os.path.join(folder, "README.md")).read() == "readme 0.2.0"
    assert os.path.isfile(os.path.join(folder, "images", "shot.png"))
    assert updater.module_version(mod + ".previous") == "0.1.0"


def test_apply_update_rolls_back_on_failure(tmp_path, monkeypatch):
    mod = _install(tmp_path)
    z = _release_zip(tmp_path / "u.zip", "0.2.0")
    real = updater.shutil.copy2
    calls = []

    def flaky(src, dst, *a, **k):
        calls.append(dst)
        if len(calls) == 2:
            raise PermissionError("file in use")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(updater.shutil, "copy2", flaky)
    with pytest.raises(updater.UpdateError, match="nothing changed"):
        updater.apply_update(z, mod)
    assert updater.module_version(mod) == "0.1.0"
    assert os.path.isfile(os.path.join(mod, "scripts", "source2_tools", "old_only.py"))


def test_apply_update_rejects_bad_zips(tmp_path):
    mod = _install(tmp_path)
    with pytest.raises(updater.UpdateError, match="unsafe"):
        updater.apply_update(_release_zip(tmp_path / "e.zip", "0.2.0", evil=True), mod)
    assert not (tmp_path / "escape.txt").exists()
    empty = tmp_path / "empty.zip"
    with zipfile.ZipFile(str(empty), "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(updater.UpdateError, match="doesn't contain"):
        updater.apply_update(str(empty), mod)
    assert updater.module_version(mod) == "0.1.0"


def test_git_checkouts_are_never_overwritten(tmp_path):
    mod = _install(tmp_path)
    os.makedirs(str(tmp_path / ".git"))
    assert updater.is_dev_checkout(mod)
    with pytest.raises(updater.UpdateError, match="git"):
        updater.apply_update(_release_zip(tmp_path / "u.zip", "0.2.0"), mod)
    assert updater.module_version(mod) == "0.1.0"


def test_this_repo_counts_as_a_checkout():
    assert updater.is_dev_checkout()


def test_check_schedule_and_skip():
    st = {"update_check": True, "update_last_check": 1000.0}
    assert not updater.should_check(st, now=1000.0 + 3600)
    assert updater.should_check(st, now=1000.0 + updater.CHECK_INTERVAL)
    assert not updater.should_check(dict(st, update_check=False), now=1e12)
    assert updater.should_check({"update_last_check": "junk"}, now=1.0 + updater.CHECK_INTERVAL)
    rel = {"version": "0.2.0"}
    assert not updater.wants(rel, {"update_skip": "0.2.0"})
    assert updater.wants(rel, {"update_skip": "0.2.0"}, manual=True)
    assert updater.wants(rel, {"update_skip": ""}) and not updater.wants(None, {})
