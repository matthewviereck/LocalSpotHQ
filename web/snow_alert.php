<?php
// snow_alert.php - the snow day alert list: sign up (POST) and one-click
// removal (GET ?e=<email>&t=<token>).
//
// A list of its own (snow_alerts.json, one level above the docroot), kept
// apart from subscribers.json on purpose: someone who asks for snow day
// alerts has not asked for the Thursday email. Shipped to the docroot by
// .github/workflows/snow-day-alert.yml, and only once an area turns alerts on.
//
// POST body: {"email": "...", "area": "phoenixville"}
// Tokens match unsubscribe.php: md5(lowercase-email + salt).

require_once __DIR__ . '/mailer.php';

$domainDir = dirname(__DIR__);
$listFile  = $domainDir . '/snow_alerts.json';
$saltFile  = $domainDir . '/.subscribe_salt';
$AREAS     = ['phoenixville', 'west-chester'];

function snow_list($file) {
    return file_exists($file) ? (json_decode(file_get_contents($file), true) ?: []) : [];
}

function snow_page($title, $message) {
    echo "<!doctype html><html><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"><title>{$title} - LocalSpot</title></head>"
        . "<body style=\"font-family:-apple-system,Segoe UI,Arial,sans-serif;color:#0f172a;max-width:480px;margin:80px auto;padding:0 16px;text-align:center;\">"
        . "<h2>{$title}</h2><p style=\"color:#64748b;\">{$message}</p>"
        . "<p><a href=\"https://www.localspothq.com/\" style=\"color:#1d4ed8;font-weight:bold;\">Back to LocalSpot</a></p></body></html>";
    exit;
}

if ($_SERVER['REQUEST_METHOD'] === 'GET') {
    $email = trim($_GET['e'] ?? '');
    $token = trim($_GET['t'] ?? '');
    if (!filter_var($email, FILTER_VALIDATE_EMAIL) || !$token || !file_exists($saltFile)) {
        snow_page('Invalid link', 'This link is incomplete or expired.');
    }
    $salt = trim(file_get_contents($saltFile));
    if (!hash_equals(md5(strtolower($email) . $salt), $token)) {
        snow_page('Invalid link', 'This link is incomplete or expired.');
    }
    $list = snow_list($listFile);
    $kept = array_values(array_filter($list, function ($s) use ($email) {
        return strcasecmp($s['email'] ?? '', $email) !== 0;
    }));
    if (count($kept) < count($list)) {
        file_put_contents($listFile, json_encode($kept, JSON_PRETTY_PRINT), LOCK_EX);
    }
    snow_page('Alerts off', htmlspecialchars($email) . ' will get no more snow day alerts.');
}

header('Content-Type: application/json');
if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    echo json_encode(['success' => false, 'error' => 'POST required']);
    exit;
}

$input = json_decode(file_get_contents('php://input'), true);
$email = filter_var(trim($input['email'] ?? ''), FILTER_VALIDATE_EMAIL);
$area  = strtolower(trim($input['area'] ?? ''));
if (!$email || strlen($email) > 254) {
    echo json_encode(['success' => false, 'error' => 'Invalid email address']);
    exit;
}
if (!in_array($area, $AREAS, true)) {
    echo json_encode(['success' => false, 'error' => 'Unknown area']);
    exit;
}

$list = snow_list($listFile);
foreach ($list as $s) {
    if (strcasecmp($s['email'] ?? '', $email) === 0 && ($s['area'] ?? '') === $area) {
        echo json_encode(['success' => true]); // already on the list for this area
        exit;
    }
}
if (count($list) >= 50000) {
    echo json_encode(['success' => false, 'error' => 'List is full']);
    exit;
}
$list[] = ['email' => $email, 'area' => $area, 'date' => date('Y-m-d H:i:s')];
if (file_put_contents($listFile, json_encode($list, JSON_PRETTY_PRINT), LOCK_EX) === false) {
    echo json_encode(['success' => false, 'error' => 'Could not save']);
    exit;
}
echo json_encode(['success' => true]);
