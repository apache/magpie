<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

# Posting the proposals as one batch

Step 6 follows this file when `<sm> post-plan` answers `mode: batch`
(two or more proposals, and the policy batches private-tracker writes).
The Step 5 confirmation already covered every comment, so they post under one prompt, not one each.

1. **Re-read before the batch.** The write lock and the re-read of each item just before writing hold for a batch too:
   re-read every item right before running the batch.
   When an item's newest activity changed since Step 5, leave it out:
   run `<sm> post-plan` again without it and `check` the new manifest (its digest changes), then show the user what was dropped and why.
2. **Check.** Write its `manifest` to its `manifest_path` with the Write tool, run its `check`,
   and show the user the summary it prints next to the confirmed list.
3. **Run.** Run its `run` with the `digest` `check` printed, as a command line of its own.
   The batch prints each entry's output after its `[i/n]` header: keep each comment URL from there for Step 7.
   It posts in seconds; as with single posts, the write lock does not serialize a run on another machine ([write-lock.md](write-lock.md)).
4. **On a `stopped` report**, read the tracker of the `unknown` entry before anything else (`issue-comments <N>`),
   tell the user which proposals were posted and which were not,
   and resume with the report's `resume` command (the renamed manifest, its `--start-at` and the same `--expect`),
   as [vetted-ops: Batches of private-tracker writes](../../../../tools/vetted-ops/README.md#batches-of-private-tracker-writes) describes.
   Never rebuild the manifest whole, or a comment that landed posts again.
