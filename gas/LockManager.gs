/**
 * LockService 기반 동시 실행 방지 및 Script Properties TTL 락 유틸.
 */
function withScriptLock(fn, waitMs) {
  var lock = LockService.getScriptLock();
  var acquired = lock.tryLock(waitMs || 25000);
  if (!acquired) {
    return { ok: false, error: 'LOCK_BUSY', message: '다른 작업이 실행 중입니다.' };
  }
  try {
    return fn();
  } finally {
    lock.releaseLock();
  }
}

function getProp(key, fallback) {
  var val = PropertiesService.getScriptProperties().getProperty(key);
  return val !== null && val !== undefined && val !== '' ? val : (fallback || '');
}

function setProps(map) {
  PropertiesService.getScriptProperties().setProperties(map, false);
}

function verifyHmacSignature(timestamp, rawBody, signature) {
  var secret = getProp('WEBHOOK_HMAC_SECRET', '');
  if (!secret || !timestamp || !signature) return false;
  var nowSec = Math.floor(Date.now() / 1000);
  var reqSec = parseInt(timestamp, 10);
  if (isNaN(reqSec) || Math.abs(nowSec - reqSec) > 300) return false;

  var bytes = Utilities.computeHmacSha256Signature(timestamp + '.' + rawBody, secret);
  var hex = bytes.map(function (b) {
    return ('0' + (b & 0xff).toString(16)).slice(-2);
  }).join('');
  return hex.toLowerCase() === String(signature).toLowerCase();
}
