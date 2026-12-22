/**
 * 올리기도우미 (Olligi) Google Apps Script 진입점.
 *
 * GAS 시간 트리거는 ±15분~1시간 오차가 있으므로 15분 간격 폴링 트리거(runScheduledBackup)로
 * 12:00 / 18:00 / 21:00 (KST) 윈도우를 확인해 로컬 앱이 꺼져 있을 때 백업 게시를 수행합니다.
 */
function doGet() {
  return ContentService
    .createTextOutput(JSON.stringify({ ok: true, app: '올리기도우미', version: '1.0.0' }))
    .setMimeType(ContentService.MimeType.JSON);
}

function doPost(e) {
  var rawBody = (e.postData && e.postData.contents) ? e.postData.contents : '{}';
  var ts = (e.parameter && e.parameter.ts) || '';
  var sig = '';
  // Google Apps Script Web App은 커스텀 헤더 접근 제한이 있으므로 본문 또는 파라미터 보조 지원
  var req = JSON.parse(rawBody);
  if (e.headers) {
    ts = ts || e.headers['X-Olligi-Timestamp'] || e.headers['x-olligi-timestamp'] || '';
    sig = e.headers['X-Olligi-Signature'] || e.headers['x-olligi-signature'] || '';
  }
  if (req._auth) {
    ts = ts || req._auth.ts || '';
    sig = sig || req._auth.sig || '';
  }
  var secret = getProp('WEBHOOK_HMAC_SECRET', '');
  if (secret && !verifyHmacSignature(ts, rawBody, sig)) {
    return jsonResponse({ ok: false, error: 'INVALID_SIGNATURE' });
  }

  var action = req.action || '';
  var payload = req.payload || {};

  if (action === 'health') {
    return jsonResponse({
      ok: true,
      app: '올리기도우미',
      version: '1.0.0',
      lastSlotKey: getProp('LAST_SLOT_KEY', ''),
      triggers: ScriptApp.getProjectTriggers().length
    });
  }

  if (action === 'sync_config') {
    var allowed = [
      'QUEUE_FOLDER_ID', 'TEMPLATES_FOLDER_ID', 'IG_USER_ID',
      'META_ACCESS_TOKEN', 'META_API_VERSION', 'SCHEDULE_TIMES_JSON',
      'COMPLETED_SUFFIX', 'IGNORE_SUFFIX', 'REELS_ENABLED', 'GEMINI_API_KEY'
    ];
    var updates = {};
    allowed.forEach(function (k) {
      if (payload[k] !== undefined && payload[k] !== null) {
        updates[k] = String(payload[k]);
      }
    });
    setProps(updates);
    return jsonResponse({ ok: true, updated: Object.keys(updates) });
  }

  if (action === 'publish_ready_folder') {
    return jsonResponse(withScriptLock(function () {
      var folder = DriveApp.getFolderById(payload.folder_id);
      return executeSingleFolder(folder);
    }));
  }

  if (action === 'status') {
    return jsonResponse({
      ok: true,
      lastSlotKey: getProp('LAST_SLOT_KEY', ''),
      lastRunAt: getProp('LAST_RUN_AT', ''),
      lastResult: getProp('LAST_RESULT', '')
    });
  }

  return jsonResponse({ ok: false, error: 'UNKNOWN_ACTION', action: action });
}

function executeSingleFolder(folder) {
  var folderId = folder.getId();
  var suffix = getProp('COMPLETED_SUFFIX', '_완료');
  var existingProps = {};
  try { existingProps = getDriveAppProperties(folderId); } catch (e) {}
  if (existingProps.olligi_ig_media_id || existingProps.autoinsta_ig_media_id) {
    var nameDone = renameFolderCompleted(folder, suffix, null);
    return { ok: true, skipped: true, reason: 'ALREADY_PUBLISHED', name: nameDone };
  }
  var lockUntil = new Date(Date.now() + 10 * 60 * 1000).toISOString();
  try {
    setDriveAppProperties(folderId, {
      olligi_status: 'PUBLISHING',
      olligi_owner: 'gas',
      olligi_lock_until: lockUntil
    });
  } catch (e) {}

  try {
    var igMediaId = publishDriveFolderViaGraph(folder);
    try {
      setDriveAppProperties(folderId, {
        olligi_status: 'COMPLETED',
        olligi_owner: 'gas',
        olligi_lock_until: '',
        olligi_ig_media_id: String(igMediaId),
        olligi_last_error: ''
      });
    } catch (e) {}
    var renamed = renameFolderCompleted(folder, suffix, null);
    setProps({ LAST_RUN_AT: new Date().toISOString(), LAST_RESULT: 'OK:' + renamed });
    return { ok: true, ig_media_id: String(igMediaId), renamed_to: renamed };
  } catch (err) {
    try {
      setDriveAppProperties(folderId, {
        olligi_status: 'FAILED',
        olligi_owner: 'gas',
        olligi_lock_until: '',
        olligi_last_error: String(err).slice(0, 35) // 키 + 값이 UTF-8 124바이트를 넘으면 저장되지 않는다
      });
    } catch (e) {}
    setProps({ LAST_RUN_AT: new Date().toISOString(), LAST_RESULT: 'ERR:' + String(err).slice(0, 120) });
    return { ok: false, error: String(err) };
  }
}

/**
 * 15분마다 실행되는 백업 스케줄러 (정각 +5분 ~ +50분 윈도우 내 누락 슬롯만 대신 게시).
 */
function runScheduledBackup() {
  var queueId = getProp('QUEUE_FOLDER_ID', '');
  if (!queueId) return;

  var times = JSON.parse(getProp('SCHEDULE_TIMES_JSON', '["12:00","18:00","21:00"]'));
  var tz = 'Asia/Seoul';
  var now = new Date();
  var dayStr = Utilities.formatDate(now, tz, 'yyyy-MM-dd');
  var hh = parseInt(Utilities.formatDate(now, tz, 'HH'), 10);
  var mm = parseInt(Utilities.formatDate(now, tz, 'mm'), 10);
  var nowMin = hh * 60 + mm;

  var matchedSlot = null;
  for (var i = 0; i < times.length; i++) {
    var parts = String(times[i]).split(':');
    var slotMin = parseInt(parts[0], 10) * 60 + parseInt(parts[1], 10);
    if (nowMin >= slotMin + 5 && nowMin <= slotMin + 50) {
      matchedSlot = dayStr + 'T' + times[i];
      break;
    }
  }
  if (!matchedSlot) return;
  if (getProp('LAST_SLOT_KEY', '') === matchedSlot) return;

  withScriptLock(function () {
    var pending = listPendingFolders(queueId);
    if (pending.length === 0) return;
    var res = executeSingleFolder(pending[0].folder);
    if (res.ok) {
      setProps({ LAST_SLOT_KEY: matchedSlot });
    }
  });
}

/**
 * 15분 간격 백업 트리거 등록 (Apps Script 편집기에서 1회 실행).
 */
function setupTriggers() {
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'runScheduledBackup') {
      ScriptApp.deleteTrigger(t);
    }
  });
  ScriptApp.newTrigger('runScheduledBackup').timeBased().everyMinutes(15).create();
}

function jsonResponse(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}
