"""Run a reviewer with only the supplied material in an empty working directory."""
import shutil
import tempfile

from . import proc


def run_reviewer(text, runner=None, role="reader", entry=None):
    """The answer of the configured command for `role` (roles.py: STUDIO_HOME/models.json; the reader
    falls back to STUDIO_REVIEW_COMMAND, then `claude -p`), or of one chosen `entry` of it, run on
    `text` in an empty directory."""
    import shlex
    from . import roles
    command = shlex.split(entry["command"]) if entry else roles.command(role) or []
    if runner is None and (not command or not shutil.which(command[0])):
        raise RuntimeError(f"No {role} command is available ({' '.join(command) or 'none configured'}). "
                           f"Name one in {roles.path()} or set STUDIO_REVIEW_COMMAND.")
    runner = runner or (lambda prompt, cwd: proc.run(command, input=prompt, capture_output=True,
                                                    text=True, timeout=1800, cwd=cwd))
    with tempfile.TemporaryDirectory(prefix="studio-review-") as empty:
        result = runner(text, empty)
    if result.returncode or not result.stdout.strip():
        detail = (result.stderr or "").strip()[-500:] or f"exit {result.returncode}, no output"
        raise RuntimeError(f"Reviewer unavailable: {detail}")
    return result.stdout
