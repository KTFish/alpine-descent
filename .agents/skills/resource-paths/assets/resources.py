import inspect
import os


class Resources:
    def __init__(
        self,
        relative_root_dir: str = "./",
        caller_path: str | None = None,
    ) -> None:
        self.root = self.get_basedir(relative_root_dir, caller_path)
        self.resources = os.path.join(self.root, "resources")

    def get_path(self, element: str) -> str:
        return os.path.join(self.resources, element)

    @staticmethod
    def get_basedir(
        relative_root_dir: str = "./",
        caller_path: str | None = None,
    ) -> str:
        if caller_path is None:
            caller_frame = inspect.stack()[2]
            caller_path = caller_frame.filename
        caller_dir_path = os.path.dirname(os.path.realpath(caller_path)).rstrip("/")
        return os.path.normpath(os.path.join(caller_dir_path, relative_root_dir))


_resources = Resources("<relative-path-to-repository-root>", __file__)


def get_path(element: str) -> str:
    """Return the absolute path for a file in the resources directory."""
    return _resources.get_path(element)
