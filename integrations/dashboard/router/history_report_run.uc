// Usage: ucode history_report_run.uc <history-dir> <restored-dir> [config-dir]
// collector.sh runs this on a timer, so reports need no open browser.
import { run } from './history_report.uc';

run(ARGV[0], ARGV[1], ARGV[2] || '/etc/cgdn1-history', time());
