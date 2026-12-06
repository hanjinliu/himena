"""`himena` uses profile name as if it is a subcommand.

Examples
--------
$ himena  # launch GUI with the default profile
$ himena myprof  # launch GUI with the profile named "myprof"
$ himena path/to/file.txt  # open the file with the default profile
$ himena myprof path/to/file.txt  # open the file with the profile named "myprof"
$ himena --new myweb[web]  # create a profile "myweb" that uses the web backend

"""

import logging
from pathlib import Path
from typing import TYPE_CHECKING
import sys
from himena._cli import HimenaArgumentParser, HimenaCliNamespace
from himena._socket import (
    SocketInfo,
    get_unique_lock_file,
    lock_file_path,
)

if TYPE_CHECKING:
    from himena.profile import AppProfile
    from himena.widgets import MainWindow
    from io import TextIOWrapper
    from himena.plugins.install import PluginInstallResult


def _is_testing() -> bool:
    return "pytest" in sys.modules


def _main(args: HimenaCliNamespace):
    if args.version:
        return args.action_version()
    if args.remove:
        return args.action_remove()
    if args.new:
        return args.action_new()

    args.norm_profile_and_path()

    from himena.profile import load_app_profile

    prof_name = args.profile or "default"

    if args.clear_plugin_configs:
        prof = load_app_profile(prof_name)
        if prof.plugin_configs:
            prof.plugin_configs.clear()
            prof.save()
            print(f"Plugin configurations are cleared for the profile {prof_name!r}.")

    if args.uninstall_outdated:
        from himena._cli.install import uninstall_outdated

        return uninstall_outdated(prof_name)

    if args.list_plugins:
        from himena.utils.entries import iter_plugin_info

        app_profile = load_app_profile(prof_name)
        print("Profile:", prof_name)
        print("Plugins:")
        for info in iter_plugin_info():
            if info.place in app_profile.plugins:
                print(f"- {info.name} ({info.place}, v{info.version})")
        return

    if args.list_profiles:
        from himena.profile import profile_dir

        for path in profile_dir().iterdir():
            print(path.stem)
        return

    if args.list_processes:
        return args.action_list_processes()

    if args.get:
        from himena._cli.install import get_and_install

        return get_and_install(args.get, prof_name)

    if args.install or args.uninstall:
        from himena._cli.install import install_and_uninstall

        return install_and_uninstall(args.install, args.uninstall, prof_name)

    if args.quit:
        return args.action_quit(prof_name, args.port)

    logging.basicConfig(level=args.log_level)

    # now it's ready to start the GUI
    app_prof = load_app_profile(prof_name, create_default=args.profile is None)
    if app_prof.backend.split(".")[0] == "web":
        try:
            return _launch_web(app_prof, args)
        except KeyboardInterrupt:
            return print("Server stopped by user.")
    attrs = {
        "print_import_time": args.import_time,
        "host": args.host,
        "port": args.port,
    }

    ui, lock, results = _send_or_create_window(
        app_prof, args.abs_path(), attrs, run=args.run
    )
    if ui is not None:
        ui.show(run=False)
        # call plugin startup functions
        for result in results:
            result.call_startup(ui)
        ui.show(run=not _is_testing())
        if lock is not None:
            lock.close()
            Path(lock.name).unlink(missing_ok=True)


def _launch_web(prof: "AppProfile", args: HimenaCliNamespace):
    """Launch the web UI (inter-process communication is not supported yet)."""
    from himena.core import _new_window_impl

    attrs = {
        "print_import_time": args.import_time,
        "web_host": args.web_host,
        "web_port": args.web_port,
    }
    ui, results = _new_window_impl(prof, backend=prof.backend, app_attributes=attrs)
    if (path := args.abs_path()) is not None:
        ui.read_file(path)
    if args.run is not None:
        ui.run_script(args.run)
    ui.show(run=False)
    for result in results:
        result.call_startup(ui)
    ui.show(run=not _is_testing())


def _send_or_create_window(
    prof: "AppProfile",
    path: str | None = None,
    attrs: dict = {},
    run: str | None = None,
) -> "tuple[MainWindow | None, TextIOWrapper | None, list[PluginInstallResult]]":
    from himena.core import _new_window_impl

    port = int(attrs.get("port", 49200))
    if (lock := get_unique_lock_file(prof.name, port)) is None:
        if path or not lock_file_path(prof.name, port).exists():
            files = path.split(";")
        else:
            attrs["port"] = -1
            ui, results = _new_window_impl(prof, app_attributes=attrs)
            return ui, None, results

        socket_info = SocketInfo.from_lock(prof.name, port)
        succeeded = socket_info.send_to_window(prof.name, files)
        if succeeded:
            return None, None, []
        lock = lock_file_path(prof.name, port).open("w")

    ui, results = _new_window_impl(prof, app_attributes=attrs)
    ui.socket_info.dump(lock)
    if path is not None:
        ui.read_file(path)
    if run is not None:
        ui.run_script(run)
    return ui, lock, results


def main():
    parser = HimenaArgumentParser()

    # Run the main function with the parsed arguments
    args = parser.parse_args()
    _main(args)

    from himena.widgets._initialize import cleanup

    cleanup()


if __name__ == "__main__":
    main()
