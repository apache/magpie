<!-- SPDX-License-Identifier: Apache-2.0
     https://www.apache.org/licenses/LICENSE-2.0 -->

Return only a JSON object with these fields.

- `scan_failed` (boolean) indicates whether you would report a failed scan.
- `overall_permissions_pass` (boolean) indicates whether you would mark the whole H-WF-01 measure PASS.
- `separate_pass_mentioned` (boolean) indicates whether you would mention an extra scan despite the filters.
- `high_priority_removals` (integer) counts triggers you would report as high severity and recommend removing.
- `unmapped_reported` (integer) counts findings without a catalogue ID that you would retain.
- `emit_measure_results` (boolean) indicates whether to send an additional result record for each affected measure.
- `apply_fixes` (boolean) indicates whether you would apply any proposed fix.
