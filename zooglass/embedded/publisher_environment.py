"""Keep publisher credentials in the owning process, out of verification children."""
import os


def child_environment():
    return {key: value for key, value in os.environ.items()
            if key not in {'ZOOGLASS_CENTRAL_TOKEN', 'ZOOGLASS_GITHUB_TOKEN'}}
