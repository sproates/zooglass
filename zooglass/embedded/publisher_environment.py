"""Keep publisher credentials in the owning process, out of verification children."""
import os


PUBLISHER_TOKENS = {'ZOOGLASS_CENTRAL_TOKEN', 'ZOOGLASS_GITHUB_TOKEN', 'NPM_TOKEN', 'NODE_AUTH_TOKEN'}


def child_environment():
    return {key: value for key, value in os.environ.items()
            if key not in PUBLISHER_TOKENS}
