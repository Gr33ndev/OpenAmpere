# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""The docker-compose.yml that scripts/install.sh writes for an installation."""

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "install.sh"

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def write_compose(folder: Path, evcc: str, tailscale: str) -> dict:
    """Run write_files of the installer (without main and without downloading the helpers)."""
    functions = folder / "functions.sh"
    functions.write_text(SCRIPT.read_text().replace('\nmain "$@"\n', "\n"))
    code = f"""
source "{functions}"
SUDO="" DIR="{folder}" COMPOSE="{folder}/docker-compose.yml"
PORT=8080 TLS_PORT=8443 TZ_NAME=Europe/Berlin EVCC_CONTAINER={evcc} TAILSCALE={tailscale}
copy_helper() {{ :; }}
chown() {{ :; }}  # the folder belongs to the user of the image only on a real installation
write_files
"""
    done = subprocess.run(["bash", "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return yaml.safe_load((folder / "docker-compose.yml").read_text())


@pytest.mark.parametrize(("evcc", "tailscale"), [("no", "no"), ("yes", "yes")])
def test_every_service_limits_its_log(tmp_path, evcc, tailscale):
    """Docker's default log grows without limit and fills SD cards over time (#168)."""
    services = write_compose(tmp_path, evcc, tailscale)["services"]
    expected = {"openampere", "updater"} | ({"evcc"} if evcc == "yes" else set()) | (
        {"tailscale"} if tailscale == "yes" else set())
    assert set(services) == expected
    for name, service in services.items():
        assert service["logging"] == {"driver": "json-file", "options": {"max-size": "10m", "max-file": "3"}}, name


@pytest.mark.parametrize("tailscale", ["no", "yes"])
def test_the_helpers_write_only_outside_the_data_folder(tmp_path, tailscale):
    """GHSA-2j3r-6fcx-9m7v: the helpers run as root, the app owns data/ and could place links there. They exchange
    files with the app in folders of their own; the app writes into their inbox only."""
    services = write_compose(tmp_path, "no", tailscale)["services"]
    helpers = [name for name in services if name in ("updater", "tailscale")]
    for name in helpers:
        for volume in services[name]["volumes"]:
            assert not volume.split(":")[0].startswith(("./data", f"{tmp_path}/data")), (name, volume)
    app = services["openampere"]["volumes"]
    assert "./update:/data/update" in app and ("./remote:/data/remote" in app) is (tailscale == "yes")
    assert (tmp_path / "update" / "inbox").is_dir()
    assert (tmp_path / "remote" / "inbox").is_dir() is (tailscale == "yes")


def run_functions(folder: Path, code: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """Runs bash code with the installer's functions loaded (without main), not interactive."""
    functions = folder / "functions.sh"
    functions.write_text(SCRIPT.read_text().replace('\nmain "$@"\n', "\n"))
    return subprocess.run(["bash", "-c", f'source "{functions}"\nSUDO=""\n{code}'], capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "HOME": str(folder / "home"), "OPENAMPERE_YES": "1", **(env or {})})


@pytest.mark.parametrize(("given", "expected"), [("/srv/openampere/", "/srv/openampere"), ("~/openampere", "HOME/openampere"),
                                                 ("~", "HOME")])
def test_the_install_folder_is_an_absolute_path(tmp_path, given, expected):
    """#222: "~" is not expanded in an answer; compose needs an absolute path for the helpers."""
    done = run_functions(tmp_path, 'DOCKER=true\ninstall_dir', {"OPENAMPERE_DIR": given})
    assert done.returncode == 0, done.stderr
    assert done.stdout == expected.replace("HOME", str(tmp_path / "home"))


def test_a_relative_install_folder_is_refused_with_a_hint(tmp_path):
    done = run_functions(tmp_path, 'DOCKER=true\ninstall_dir', {"OPENAMPERE_DIR": "openampere"})
    assert done.returncode != 0 and "vollständigen Pfad" in done.stderr


def test_an_earlier_installation_in_another_folder_is_found(tmp_path):
    """#222: a second run must update that installation, not set up a second one in /opt/openampere."""
    earlier = tmp_path / "srv" / "oa"
    earlier.mkdir(parents=True)
    (earlier / "docker-compose.yml").write_text("services: {}\n")
    done = run_functions(tmp_path, f'docker() {{ echo "{earlier}"; }}\nDOCKER=docker\ninstall_dir')
    assert done.returncode == 0, done.stderr
    assert done.stdout == str(earlier)


def synology(tmp_path, *volumes: str) -> str:
    """Bash code that makes the installer see a Synology with these folders on its volumes."""
    for volume in volumes:
        (tmp_path / volume).mkdir(parents=True, exist_ok=True)
    return f'is_synology() {{ true; }}\nvolumes() {{ ls -d "{tmp_path}"/volume[0-9]*; }}\ndocker() {{ :; }}\nDOCKER=docker\n'


@pytest.mark.parametrize(("folders", "expected"), [
    (["volume1"], "volume1/docker/openampere"),
    (["volume1", "volume2/docker"], "volume2/docker/openampere"),  # where the shared folder "docker" is
])
def test_a_synology_gets_a_folder_on_a_volume(tmp_path, folders, expected):
    """#676, #829: a DSM update can reset /opt, and the history would be gone with it."""
    done = run_functions(tmp_path, synology(tmp_path, *folders) + "install_dir")
    assert done.returncode == 0, done.stderr
    assert done.stdout == str(tmp_path / expected)


def test_an_installation_moved_to_another_volume_is_found(tmp_path):
    """Without this, the first volume with a folder "docker" would get a second, empty installation."""
    code = synology(tmp_path, "volume1/docker/openampere", "volume2/docker/openampere")
    moved = tmp_path / "volume2" / "docker" / "openampere"
    (moved / "docker-compose.yml").write_text("services: {}\n")
    assert run_functions(tmp_path, code + "install_dir").stdout == str(moved)


def test_other_systems_keep_the_default_folder(tmp_path):
    done = run_functions(tmp_path, "is_synology() { false; }\ndocker() { :; }\nDOCKER=docker\ninstall_dir")
    assert done.stdout == "/opt/openampere"
    done = run_functions(tmp_path, "is_synology() { false; }\nDIR=/opt/openampere\nhint_folder")
    assert done.returncode == 0 and done.stdout == ""


def test_a_synology_installation_outside_the_volumes_is_kept_with_a_warning(tmp_path):
    earlier = tmp_path / "opt" / "openampere"
    earlier.mkdir(parents=True)
    (earlier / "docker-compose.yml").write_text("services: {}\n")
    code = synology(tmp_path, "volume1") + f'docker() {{ echo "{earlier}"; }}\n'
    assert run_functions(tmp_path, code + "install_dir").stdout == str(earlier)
    assert "DSM-Update" in run_functions(tmp_path, code + f'DIR="{earlier}"\nhint_folder').stdout
    fine = run_functions(tmp_path, code + "has_shared_folder() { true; }\nDIR=/volume1/docker/openampere\nhint_folder")
    assert fine.returncode == 0 and fine.stdout == ""


def test_a_missing_shared_folder_on_a_synology_stops_the_installation(tmp_path):
    """mkdir would create an ordinary folder that File Station and Hyper Backup do not show."""
    code = synology(tmp_path, "volume1") + "DIR=/volume1/docker/openampere\n"
    done = run_functions(tmp_path, code + "has_shared_folder() { false; }\nhint_folder")
    assert done.returncode != 0 and "Gemeinsamer Ordner" in done.stdout and "nichts installiert" in done.stderr
    assert run_functions(tmp_path, 'has_shared_folder /usr/bin/openampere').returncode == 0
    assert run_functions(tmp_path, 'has_shared_folder /usr/no-such-folder/openampere').returncode != 0


def test_a_failed_download_keeps_the_helper_that_is_there(tmp_path):
    """#222: an empty or cut updater.sh made the update helper crash on every start."""
    install = tmp_path / "install"  # not next to the script copy: copy_helper downloads
    install.mkdir()
    (install / "updater.sh").write_text("old helper\n")
    done = run_functions(tmp_path, f'DIR="{install}"\ncurl() {{ printf "half"; return 22; }}\ncopy_helper updater.sh')
    assert done.returncode != 0 and "herunterladen" in done.stderr
    assert (install / "updater.sh").read_text() == "old helper\n"
    assert not (install / "updater.sh.new").exists()

    done = run_functions(tmp_path, f'DIR="{install}"\ncurl() {{ printf "new helper\\n"; }}\ncopy_helper updater.sh')
    assert done.returncode == 0, done.stderr
    assert (install / "updater.sh").read_text() == "new helper\n"


def test_a_helper_that_cannot_be_saved_is_not_reported_as_a_failed_download(tmp_path):
    """#676: the owner was told to check the internet connection, but the step that failed may be saving."""
    missing = tmp_path / "missing"  # cp into a folder that does not exist fails like a full or read-only disk
    done = run_functions(tmp_path, f'DIR="{missing}"\ncurl() {{ printf "helper\\n"; }}\ncopy_helper updater.sh')
    assert done.returncode != 0
    assert "speichern" in done.stderr and "herunterladen" not in done.stderr

    done = run_functions(tmp_path, f'DIR="{tmp_path}"\ncurl() {{ return 0; }}\ncopy_helper updater.sh')
    assert done.returncode != 0 and "herunterladen" in done.stderr
    assert not (tmp_path / "updater.sh").exists() and not (tmp_path / "updater.sh.new").exists()


def test_the_update_helper_image_is_pinned_by_digest(tmp_path):
    """The helper has access to Docker: a fixed image, not whatever a moving tag points to today."""
    image = write_compose(tmp_path, "no", "no")["services"]["updater"]["image"]
    assert image.startswith("docker.io/library/docker:") and "@sha256:" in image


def test_the_app_runs_without_extra_privileges(tmp_path):
    app = write_compose(tmp_path, "no", "no")["services"]["openampere"]
    assert app["cap_drop"] == ["ALL"] and app["security_opt"] == ["no-new-privileges:true"]
