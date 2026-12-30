"""Entry point: ``python -m machine_etl`` launches the desktop GUI."""

from machine_etl.gui.app import MachineETLAppGUI


def main() -> None:
    app = MachineETLAppGUI()
    app.mainloop()


if __name__ == "__main__":
    main()
