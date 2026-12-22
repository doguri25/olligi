/**
 * Google Drive 폴더 스캔, appProperties 메타데이터 관리, _완료 리네임, 임시 공개.
 */
var COMPLETED_SUFFIX_DEFAULT = '_완료';
var IGNORE_SUFFIX_DEFAULT = '_보류';

/** 이름이 겹치면 '_완료_2'처럼 번호가 붙으므로 함께 완료로 본다. */
function isCompletedName(name, suffix) {
  var i = name.lastIndexOf(suffix);
  return !!suffix && i >= 0 && /^(_\d+)?$/.test(name.slice(i + suffix.length));
}

function getDriveAppProperties(fileId) {
  var meta = Drive.Files.get(fileId, { fields: 'id,name,appProperties' });
  return meta.appProperties || {};
}

function setDriveAppProperties(fileId, props) {
  Drive.Files.update({ appProperties: props }, fileId, null, { fields: 'id,appProperties' });
}

function listPendingFolders(queueFolderId) {
  var completedSuffix = getProp('COMPLETED_SUFFIX', COMPLETED_SUFFIX_DEFAULT);
  var ignoreSuffix = getProp('IGNORE_SUFFIX', IGNORE_SUFFIX_DEFAULT);
  var parent = DriveApp.getFolderById(queueFolderId);
  var iter = parent.getFolders();
  var results = [];
  var existingNames = {};

  while (iter.hasNext()) {
    var f = iter.next();
    var name = f.getName();
    existingNames[name] = true;
    if (isCompletedName(name, completedSuffix) || name.endsWith(ignoreSuffix)) continue;

    var props = {};
    try {
      props = getDriveAppProperties(f.getId());
    } catch (e) {
      props = {};
    }
    // 이미 ig_media_id가 있으면 중복 게시 차단 (리네임 누락 시 리네임만 복구)
    if (props.olligi_ig_media_id || props.autoinsta_ig_media_id) {
      renameFolderCompleted(f, completedSuffix, existingNames);
      continue;
    }
    // 게시 도중 끊긴 폴더는 이미 올라갔을 수 있다. PC 앱이 확인을 요청하도록 두고 여기서는 다시 올리지 않는다.
    if (props.olligi_status === 'PUBLISHING') continue;
    if (props.olligi_status === 'PAUSED' && props.olligi_last_error === 'PUBLISH_UNKNOWN') continue;
    if (props.olligi_status === 'PREPARING') {
      if (props.olligi_lock_until && new Date(props.olligi_lock_until).getTime() > Date.now()) {
        continue;
      }
    }
    results.push({ folder: f, id: f.getId(), name: name, createdAt: f.getDateCreated(), props: props });
  }

  results.sort(function (a, b) { return a.createdAt - b.createdAt; });
  return results;
}

function renameFolderCompleted(folder, suffix, existingNames) {
  var current = folder.getName();
  if (isCompletedName(current, suffix)) return current;
  var candidate = current + suffix;
  var idx = 2;
  while (existingNames && existingNames[candidate]) {
    candidate = current + suffix + '_' + idx;
    idx++;
  }
  folder.setName(candidate);
  return candidate;
}

function readFolderCaptionAndMedia(folder) {
  var files = folder.getFiles();
  var txtFiles = [];
  var images = [];
  var videos = [];
  while (files.hasNext()) {
    var f = files.next();
    var n = f.getName().toLowerCase();
    if (n.endsWith('.txt') && n !== 'caption_ai.txt' && n !== 'readme.txt') {
      txtFiles.push(f);
    } else if (/\.(jpg|jpeg|png|webp)$/.test(n) && n.indexOf('template') !== 0 && n.indexOf('overlay') !== 0) {
      images.push(f);
    } else if (/\.(mp4|mov)$/.test(n)) {
      videos.push(f);
    }
  }
  txtFiles.sort(function (a, b) {
    var an = a.getName().toLowerCase();
    var bn = b.getName().toLowerCase();
    if (an === 'caption.txt') return -1;
    if (bn === 'caption.txt') return 1;
    if (an === 'script.txt') return -1;
    if (bn === 'script.txt') return 1;
    return an < bn ? -1 : 1;
  });
  images.sort(function (a, b) { return a.getName().localeCompare(b.getName(), undefined, { numeric: true }); });
  var caption = txtFiles.length > 0 ? txtFiles[0].getBlob().getDataAsString('UTF-8').trim() : '';
  return { caption: caption, images: images, videos: videos };
}
