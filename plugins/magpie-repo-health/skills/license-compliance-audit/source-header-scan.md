<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# license-compliance-audit — source file SPDX header scan

## Scan: source file SPDX headers

Sample source files and check for `SPDX-License-Identifier:` headers.
The check inspects the first **10 lines** of each source file.

### GitHub repo (from the saved tree)

```bash
grep -E '\.(py|java|go|rs|ts|js|jsx|tsx|c|h|cpp|cc|cs|rb|scala|kt|sh|bash)$' <workspace>/saved/lca-tree.txt \
  | grep -Ev '^(vendor|node_modules|dist|build|target|\.git|__pycache__|\.venv|venv)/' \
  > <workspace>/lca-source-files.txt
wc -l <workspace>/lca-source-files.txt   # surface count to user
```

Each sampled file is one `repo-file` read, so a remote audit samples at most **50** files
(prioritise files in `src/`, the root, and any `main.*` or `app.*` file) and notes the sampling in the report.
For a larger sample, audit a local checkout.

Write the sampled paths, one per line, to `<workspace>/lca-sample.txt`.
Fetch each as its own command, numbering the saves by the path's line in that file,
with the path in single quotes:

```bash
~/.claude/magpie/vetted-ops/launcher/vetted-op vetted-op-read --caller license-compliance-audit --save lca-src-<n>.b64 repo-file '<path>' HEAD
```

Fetch only a path that matches `^[A-Za-z0-9._][A-Za-z0-9._/-]*$` and has no `..` segment;
`repo-file` refuses any other, so record it as **uninspected** without running the read.
A read that fails (a file of about 1 MiB or more, which the contents API does not return inline, or an API error)
is also **uninspected**, and the run continues.
An unavailable API response is never evidence that the source file lacks an SPDX header.

Then check the saved files locally:

```bash
n=0
while IFS= read -r path; do
  n=$((n + 1))
  saved="<workspace>/saved/lca-src-$n.b64"
  if [ -s "$saved" ] && raw=$(tr -d '\n' < "$saved" | base64 --decode 2>/dev/null); then
    spdx=$(printf '%s\n' "$raw" | awk 'NR <= 10' | grep -F "SPDX-License-Identifier" | head -1)
    printf '%s\t%s\n' "$path" "${spdx:-MISSING}"
  else
    printf '%s\tUNINSPECTED\n' "$path"
  fi
done < <workspace>/lca-sample.txt > <workspace>/lca-remote-headers.txt
```

### Local checkout

```bash
# Find source files (excluding vendor/build dirs)
find <path> -type f \
  \( -name "*.py" -o -name "*.java" -o -name "*.go" -o -name "*.rs" \
     -o -name "*.ts" -o -name "*.js" -o -name "*.jsx" -o -name "*.tsx" \
     -o -name "*.c" -o -name "*.h" -o -name "*.cpp" -o -name "*.cc" \
     -o -name "*.cs" -o -name "*.rb" -o -name "*.scala" -o -name "*.kt" \
     -o -name "*.sh" -o -name "*.bash" \) \
  -not -path "*/vendor/*" \
  -not -path "*/node_modules/*" \
  -not -path "*/.git/*" \
  -not -path "*/dist/*" \
  -not -path "*/build/*" \
  -not -path "*/target/*" \
  -not -path "*/__pycache__/*" \
  -not -path "*/.venv/*" \
  -not -path "*/venv/*" \
  > <workspace>/lca-source-files.txt
wc -l <workspace>/lca-source-files.txt

# Files missing SPDX header (check first 10 lines of each)
while IFS= read -r f; do
  head -10 "$f" | grep -qF "SPDX-License-Identifier" || echo "$f"
done < <workspace>/lca-source-files.txt > <workspace>/lca-missing-spdx.txt

# Files with wrong SPDX expression (grep for any SPDX line, then filter)
while IFS= read -r f; do
  spdx=$(head -10 "$f" | grep "SPDX-License-Identifier" | head -1)
  if [ -n "$spdx" ] && ! echo "$spdx" | grep -qF "<declared-spdx>"; then
    echo "$f: $spdx"
  fi
done < <workspace>/lca-source-files.txt > <workspace>/lca-wrong-spdx.txt
```
