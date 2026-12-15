# conftest.py
def pytest_addoption(parser):
    parser.addoption(
        "--torchbearer",
        action="store_true",
        default=False,
        help="Run torchbearer tests",
    )


def pytest_collection_modifyitems(config, items):
    import pytest

    if config.getoption("--torchbearer"):
        return

    skip_torchbearer = pytest.mark.skip(reason="Use --torchbearer to run these tests")

    for item in items:
        if "test_torchbearer.py" in item.nodeid:
            item.add_marker(skip_torchbearer)

