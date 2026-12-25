"""Parse every PowerShell block in the workflow with the real PowerShell parser.

A `run:` block is not checked by anything until the job that contains it runs,
and a job gated on `if: startsWith(github.ref, 'refs/tags/')` may not run for
months — so a mistake in the release job sits there until the moment it is
needed. Twice already a PowerShell problem in this workflow surfaced as a
ParserError naming a token rather than as anything about what was wrong.

Blocks are extracted the way Actions runs them, which means **the YAML block
scalar's common indentation is stripped first**. That matters: a PowerShell
here-string needs its closing `"@` at column 0, and written inside an indented
`run: |` block it looks as though it cannot be — but the stripping puts it
there. Checking the raw file rather than the de-indented block would report a
problem that does not exist.

Each block is then written to a temporary .ps1 **with a BOM** and handed to
`[Parser]::ParseFile`. The BOM is not incidental — without it Windows
PowerShell 5.1 reads the file in the ANSI codepage and the Korean in these
blocks turns to mojibake, which is a different bug wearing the same clothes.

    python scripts/check_workflow_powershell.py .github/workflows/build.yml
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile

# `${{ … }}` is filled in by Actions, not by PowerShell. Left alone it is a
# syntax error everywhere it appears, so it is replaced by a literal.
EXPRESSION = re.compile(r"\$\{\{[^}]*\}\}")

# One PowerShell for every block. Starting it is most of the cost — over half a
# second each on a hosted runner — and the parser itself takes milliseconds.
# Every file gets a marker line whatever happens to it, so a block that was
# never reached cannot be mistaken for one that passed.
MARKER = "@@block "
PARSE = (
    "Get-ChildItem -LiteralPath '{folder}' -Filter *.ps1 | Sort-Object Name | "
    "ForEach-Object {{ "
    "  $errors = $null; $tokens = $null; "
    "  Write-Output ('" + MARKER + "' + $_.BaseName); "
    "  [System.Management.Automation.Language.Parser]::ParseFile("
    "    $_.FullName, [ref]$tokens, [ref]$errors) | Out-Null; "
    "  if ($errors -and $errors.Count -gt 0) {{ "
    "    $errors | ForEach-Object {{ "
    "      Write-Output \"L$($_.Extent.StartLineNumber): $($_.Message)\" }} }} "
    "  else {{ Write-Output 'OK' }} }}"
)
PARSE_TIMEOUT_SECONDS = 120


def blocks(text: str):
    """(step name, shell, script) for every `run: |` block."""
    lines = text.splitlines()
    name, shell = "?", ""
    index = 0
    while index < len(lines):
        line = lines[index]
        stripped = line.strip()
        if stripped.startswith("- name:"):
            name, shell = stripped[len("- name:"):].strip(), ""
        elif stripped.startswith("shell:"):
            shell = stripped[len("shell:"):].strip()
        elif re.match(r"^\s*run: \|", line):
            indent = len(line) - len(line.lstrip())
            body, index = [], index + 1
            while index < len(lines):
                current = lines[index]
                if current.strip() and (len(current) - len(current.lstrip())) <= indent:
                    break
                body.append(current[indent + 2:] if len(current) > indent else "")
                index += 1
            yield name, shell, "\n".join(body)
            continue
        index += 1


def is_ours(shell: str, script: str, text: str) -> bool:
    """Whether a block is PowerShell that this check should parse."""
    # bash on Linux runners; only the PowerShell ones are ours to parse
    if shell not in ("pwsh", "powershell", ""):
        return False
    if shell == "" and "runs-on: windows" not in text:
        return False
    if not script.strip():
        return False
    # a default-shell block on a windows runner is pwsh, but a matrix job
    # also runs on Linux — those are plain commands, not scripts
    return shell != "" or bool(re.search(r"[\$\{\}]", script))


def split_results(output: str) -> dict[str, str]:
    """Block id -> what the parser said about it, from the marked output."""
    results: dict[str, str] = {}
    for section in output.split(MARKER)[1:]:
        block_id, _, verdict = section.partition("\n")
        results[block_id.strip()] = verdict.strip()
    return results


def parse_all(scripts: list[str]) -> list[str]:
    """The parser's verdict on each script, in order. "OK" means it parses."""
    with tempfile.TemporaryDirectory() as folder:
        for index, script in enumerate(scripts):
            cleaned = EXPRESSION.sub("PLACEHOLDER", script)
            with open(os.path.join(folder, f"{index:04d}.ps1"), "wb") as handle:
                handle.write(b"\xef\xbb\xbf" + cleaned.encode("utf-8"))
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive",
             "-ExecutionPolicy", "Bypass", "-Command",
             PARSE.format(folder=folder.replace("'", "''"))],
            capture_output=True, timeout=PARSE_TIMEOUT_SECONDS)
    results = split_results(result.stdout.decode("utf-8", errors="replace"))
    return [results.get(f"{index:04d}", "") or "no verdict from the parser"
            for index in range(len(scripts))]


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else ".github/workflows/build.yml"
    with open(path, encoding="utf-8") as handle:
        text = handle.read()

    ours = [(name, shell, script) for name, shell, script in blocks(text)
            if is_ours(shell, script, text)]
    if not ours:
        print("검사한 블록이 없습니다 — 추출이 깨졌을 수 있습니다", file=sys.stderr)
        return 2

    failures = 0
    for (name, shell, _), output in zip(ours, parse_all([s for _, _, s in ours])):
        if output == "OK":
            print(f"  OK    {shell or 'default':<11} {name}")
            continue
        failures += 1
        print(f"  FAIL  {shell or 'default':<11} {name}")
        for line in output.splitlines():
            print(f"          {line}")

    print(f"\n{len(ours)}개 블록 검사, 실패 {failures}개")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
