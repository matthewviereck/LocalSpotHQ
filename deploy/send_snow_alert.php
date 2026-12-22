<?php
/**
 * send_snow_alert.php - the snow day alert email.
 *
 * Runs ON THE SERVER (the alert list never leaves Hostinger), triggered over
 * SSH by .github/workflows/snow-day-alert.yml, which also uploads the alert
 * file this reads. The forecast, the decision to alert and the email body
 * are all made in Python (pipeline/snowday_alert.py); this script only
 * matches each area's alert to its list and sends.
 *
 * Sends at most one alert per area per school morning (marker file).
 *
 * Flags:
 *   --data=<path>   the alert file (default: scripts/snow_alert.json)
 *   --dry-run       log who would be mailed, send nothing
 *   --to=<email>    send one copy per alerting area to that address only; no marker
 */
date_default_timezone_set('America/New_York');

$HOME_DIR   = getenv('HOME') ?: '/home/u277879645';
$DOMAIN_DIR = $HOME_DIR . '/domains/localspothq.com';
$DOCROOT    = $DOMAIN_DIR . '/public_html';
$LIST_FILE  = $DOMAIN_DIR . '/snow_alerts.json';
$SALT_FILE  = $DOMAIN_DIR . '/.subscribe_salt';
$LOG_DIR    = $DOMAIN_DIR . '/logs';
$MARKER     = $LOG_DIR . '/.last_snow_alert';
$SITE       = 'https://www.localspothq.com/';

require_once $DOCROOT . '/mailer.php';

$opts = ['dry-run' => false, 'to' => '', 'data' => $DOMAIN_DIR . '/scripts/snow_alert.json'];
foreach (array_slice($argv ?? [], 1) as $arg) {
    if ($arg === '--dry-run') $opts['dry-run'] = true;
    elseif (strpos($arg, '--to=') === 0) $opts['to'] = substr($arg, 5);
    elseif (strpos($arg, '--data=') === 0) $opts['data'] = substr($arg, 7);
}
@mkdir($LOG_DIR, 0755, true);

function snowLog($msg) {
    global $LOG_DIR;
    $line = '[' . date('Y-m-d H:i:s') . "] {$msg}\n";
    echo $line;
    @file_put_contents($LOG_DIR . '/snow_alert.log', $line, FILE_APPEND | LOCK_EX);
}

$data = file_exists($opts['data']) ? json_decode(file_get_contents($opts['data']), true) : null;
if (!$data || empty($data['areas'])) {
    snowLog('no alert file or no areas in it, nothing to send');
    exit(0);
}
if (!file_exists($SALT_FILE)) {
    file_put_contents($SALT_FILE, bin2hex(random_bytes(16)), LOCK_EX);
    @chmod($SALT_FILE, 0600);
}
$salt   = trim(file_get_contents($SALT_FILE));
$list   = file_exists($LIST_FILE) ? (json_decode(file_get_contents($LIST_FILE), true) ?: []) : [];
$sentOn = file_exists($MARKER) ? (json_decode(file_get_contents($MARKER), true) ?: []) : [];
$testOnly = $opts['to'] !== '';

foreach ($data['areas'] as $area) {
    $slug = $area['slug'] ?? '';
    $target = $area['target'] ?? '';
    if (empty($area['alert'])) {
        snowLog("{$slug}: below the alert line for {$target}, nothing to send");
        continue;
    }
    $recipients = [];
    foreach ($list as $s) {
        if (($s['area'] ?? '') === $slug && filter_var($s['email'] ?? '', FILTER_VALIDATE_EMAIL)) {
            $recipients[strtolower($s['email'])] = $s['email'];
        }
    }
    $recipients = $testOnly ? [$opts['to']] : array_values($recipients);

    if ($opts['dry-run']) {
        snowLog("{$slug}: DRY RUN, would mail " . count($recipients) . " for {$target}, subject \"{$area['subject']}\"");
        continue;
    }
    if (!$testOnly && ($sentOn[$slug] ?? '') === $target) {
        snowLog("{$slug}: already sent for {$target}");
        continue;
    }
    if (!$recipients) {
        snowLog("{$slug}: nobody on the alert list, nothing to send");
        continue;
    }
    $sent = 0;
    foreach ($recipients as $email) {
        $unsub = $SITE . 'snow_alert.php?e=' . urlencode($email) . '&t=' . md5(strtolower($email) . $salt);
        $body = str_replace('{{UNSUB}}', $unsub, $area['body']);
        if (localspot_mail($email, $area['subject'], $body, 'LocalSpot ' . $area['name'],
                           ['List-Unsubscribe' => "<{$unsub}>"])) $sent++;
    }
    snowLog("{$slug}: sent {$sent}/" . count($recipients) . " for {$target}" . ($testOnly ? ' [test copy only]' : ''));
    if (!$testOnly && $sent > 0) {
        $sentOn[$slug] = $target;
        file_put_contents($MARKER, json_encode($sentOn), LOCK_EX);
    }
}
