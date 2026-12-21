# Use trending-new in scripts

[Install](install.md) · [Guide](guide.md) · [Options](options.md) · **Automation** · [Troubleshooting](troubleshooting.md) · [Reference](reference.md)

**A check with `--json` alone records the entries it prints.** Decide whether a script should affect what you see next time you open a terminal.

- To preview the same results you would see yourself, [add `--peek`](#get-new-entries-as-json).
- To send each project to a scheduled job once, [give the job its own history](#schedule-a-daily-check).
- To work with entries you’ve already seen, [read your history](#export-your-history).

**A check can miss a page and still succeed.** If a site is down, the check returns and records everything else, names the missing pages on standard error in a line with *Could not check*, and exits with status 0. What is missing stays new, so a later run returns it. The status is 1 only if no page arrived or the request itself was wrong. See [when a page fails](reference.md#when-a-page-fails).

## Get new entries as JSON

```bash
trending-new daily --peek --json
```

A successful check writes one JSON array to standard output. An empty array (`[]`) is a valid result. Retry notes, missing pages, and errors go to standard error. See the [JSON fields and examples](reference.md#json-output).

To get just the repository URLs with [jq](https://jqlang.org/), check that the command succeeded before passing the array to `jq`.

```bash
entries=$(trending-new daily --peek --json) &&
  printf '%s\n' "$entries" | jq -r '.[].url'
```

The `&&` matters. A simple pipeline can hide an error from the first command. Check the [exit status](reference.md#exit-status) even if the output looks complete.

You can also preview this week’s developers.

```bash
trending-new weekly --developers --peek --json
```

## Schedule a daily check

Suppose you want a file each morning with the projects your job hasn’t seen yet. The job should remember its own results, leaving your personal history alone.

**1. Find the executable.** Cron often has a shorter search path than your terminal.

```bash
command -v trending-new
```

**2. Save this script** as `$HOME/trending-daily.sh`. Replace `$HOME/.local/bin/trending-new` if the path above differs.

```bash
export XDG_DATA_HOME="$HOME/.trending-new-cron"
folder="$HOME/trending"
output="$folder/$(date +%Y-%m-%d-%H%M%S)-$$.json"

mkdir -p "$folder" &&
  "$HOME/.local/bin/trending-new" daily --json > "$output.part" &&
  mv "$output.part" "$output"
```

Use an **absolute path** for `XDG_DATA_HOME`. A relative path is ignored, so the job could end up using your personal [history file](reference.md#files). The process ID (`$$`) gives overlapping jobs separate output files.

**3. Try it once.** This first run records today’s results in the job’s history.

```bash
sh "$HOME/trending-daily.sh"
```

Look for a dated `.json` file in `~/trending`. A failed check can leave a `.part` file. Check the error before using its contents. If only the final `mv` failed, the `.part` file holds the complete results. They’re already recorded, so rename the file instead of repeating the check.

**4. Schedule it.** For a check at 09:00 every day, add this line to your crontab.

```text
0 9 * * * sh "$HOME/trending-daily.sh"
```

Keeping `date` in the script avoids cron’s special handling of `%`. If the job reports a locale error, set a UTF-8 locale available on your machine, such as `LANG=C.UTF-8`, in the script.

## Export your history

For the most recent entries, use `trending-new history --json`. To export more, set a limit above the number of entries you expect. The examples below write separate files and replace any existing files with the same names.

```bash
trending-new history --json --limit 1000000 > repositories.json
```

```bash
trending-new history --developers --json --limit 1000000 > developers.json
```

These are snapshots of what you saw. Star counts and gains reflect the first time each entry was recorded. History filters apply before the limit, including for JSON.

## When runs overlap

Checks that record into the same history take turns. If another check holds the write lock for more than five seconds, try again after it finishes. A preview needs only read access.

If you see *Results were printed but could not be recorded*, the next check may return the same entries. See [how a run works](reference.md#how-a-run-works) for the order of events.
