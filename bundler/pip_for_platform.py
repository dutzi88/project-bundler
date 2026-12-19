"""pip mit den Umgebungsmarkern einer anderen Zielplattform ausfuehren.

`pip download --platform win_amd64` waehlt zwar passende Wheels, wertet Marker wie
`sys_platform == "win32"` aber weiterhin fuer den laufenden Rechner aus. Pakete, die nur auf der
Zielplattform gebraucht werden (z. B. colorama fuer click), fehlen dann im Offline-Paket.

Aufruf: python pip_for_platform.py <platform-tag> <python-version|""> <pip-Argumente ...>
"""
import sys


def target_markers(platform: str, python_version: str) -> dict:
    tag = platform.lower()
    if tag.startswith("win"):
        arch = {"win_amd64": "AMD64", "win_arm64": "ARM64"}.get(tag, "x86")
        env = {"os_name": "nt", "sys_platform": "win32", "platform_system": "Windows", "platform_machine": arch}
    elif tag.startswith("macosx"):
        env = {"os_name": "posix", "sys_platform": "darwin", "platform_system": "Darwin",
               "platform_machine": "arm64" if tag.endswith("arm64") else "x86_64"}
    elif "linux" in tag:
        env = {"os_name": "posix", "sys_platform": "linux", "platform_system": "Linux"}
        for arch in ("x86_64", "aarch64", "armv7l", "i686"):
            if tag.endswith(arch):
                env["platform_machine"] = arch
    else:
        env = {}
    if python_version:
        parts = python_version.split(".")
        env["python_version"] = ".".join(parts[:2])
        env["python_full_version"] = ".".join((parts + ["0", "0"])[:3])
    return env


def main() -> int:
    platform, python_version, *pip_args = sys.argv[1:]
    from pip._internal.cli.main import main as pip_main
    from pip._vendor.packaging import markers

    original = markers.default_environment
    override = target_markers(platform, python_version)
    markers.default_environment = lambda: {**original(), **override}
    return pip_main(pip_args)


if __name__ == "__main__":
    sys.exit(main())
