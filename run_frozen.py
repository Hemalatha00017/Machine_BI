import runpy

if __name__ == "__main__":
    # This reproduces `python -m machine_etl` exactly - including how
    # relative imports inside the package resolve - which a plain
    # `import machine_etl.__main__` would NOT do correctly.
    runpy.run_module("machine_etl", run_name="__main__")
