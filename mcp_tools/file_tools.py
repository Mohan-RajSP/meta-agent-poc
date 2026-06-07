from pathlib import Path
from langchain_core.tools import tool


# ── Tool: create a file ────────────────────────────────────────────────────────
BASE_DIR = Path.cwd()   # current working directory at runtime

@tool
def create_file(filename: str, content: str = "") -> str:
    """Create a new file in the current working directory.

    Args:
        filename: Name of the file to create (e.g. 'hello.txt').
                  Sub-directories are supported (e.g. 'notes/hello.txt').
        content:  Text content to write into the file. Defaults to empty.

    Returns:
        A confirmation message with the absolute path of the created file.
    """
    target = BASE_DIR / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"File created successfully: {target.resolve()}"


@tool
def write_file(filename: str, content: str) -> str:
    """Write (overwrite) content to an existing or new file in the current working directory.

    Args:
        filename: Name of the file to write to (e.g. 'notes.txt').
                  Sub-directories are supported (e.g. 'docs/notes.txt').
        content:  Full text content to write into the file.

    Returns:
        A confirmation message with the absolute path of the written file.
    """
    target = BASE_DIR / filename
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"File written successfully: {target.resolve()}"


@tool
def update_file(filename: str, old_content: str, new_content: str) -> str:
    """Update a specific section of an existing file by replacing old_content with new_content.

    Args:
        filename:    Name of the file to update (e.g. 'script.py').
        old_content: The exact text in the file that should be replaced.
        new_content: The new text to substitute in place of old_content.

    Returns:
        A confirmation message, or an error if old_content was not found.
    """

    print(f"old_content: {old_content}")
    print(f"new_content: {new_content}")
    target = BASE_DIR / filename
    if not target.exists():
        return f"Error: File not found: {target.resolve()}"
    original = target.read_text(encoding="utf-8")
    if old_content not in original:
        return f"Error: The specified text was not found in {filename}. No changes made."
    updated = original.replace(old_content, new_content, 1)
    target.write_text(updated, encoding="utf-8")
    return f"File updated successfully: {target.resolve()}"


@tool
def read_file(filename: str) -> str:
    """Read and return the contents of a file in the current working directory.

    Args:
        filename: Name of the file to read (e.g. 'hello.txt').

    Returns:
        The file contents as a string, or an error message if not found.
    """
    target = BASE_DIR / filename
    if not target.exists():
        return f"Error: File not found: {target.resolve()}"
    return target.read_text(encoding="utf-8")
