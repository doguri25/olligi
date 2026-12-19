/**
 * Meta Instagram Graph API 게시 모듈 (IMAGE / CAROUSEL / REELS).
 */
function igApiBase() {
  var ver = getProp('META_API_VERSION', 'v21.0');
  return 'https://graph.facebook.com/' + ver;
}

function igRequest(method, path, params) {
  var token = getProp('META_ACCESS_TOKEN', '');
  if (!token) throw new Error('META_ACCESS_TOKEN Script Property가 설정되지 않았습니다.');
  var url = igApiBase() + '/' + path.replace(/^\//, '');
  var options = { method: method, muteHttpExceptions: true };

  if (method.toLowerCase() === 'get') {
    var qs = ['access_token=' + encodeURIComponent(token)];
    Object.keys(params || {}).forEach(function (k) {
      qs.push(encodeURIComponent(k) + '=' + encodeURIComponent(params[k]));
    });
    url += '?' + qs.join('&');
  } else {
    var payload = Object.assign({ access_token: token }, params || {});
    options.payload = payload;
  }

  var resp = UrlFetchApp.fetch(url, options);
  var text = resp.getContentText();
  var data = JSON.parse(text);
  if (resp.getResponseCode() >= 400 || data.error) {
    throw new Error('Meta API 오류: ' + text);
  }
  return data;
}

function waitForIgContainer(containerId, maxTries) {
  var tries = maxTries || 20;
  for (var i = 0; i < tries; i++) {
    var status = igRequest('get', containerId, { fields: 'status_code,status' });
    var code = String(status.status_code || 'FINISHED').toUpperCase();
    if (code === 'FINISHED' || code === 'PUBLISHED') return true;
    if (code === 'ERROR' || code === 'EXPIRED') {
      throw new Error('컨테이너 실패: ' + JSON.stringify(status));
    }
    Utilities.sleep(3000);
  }
  throw new Error('컨테이너 처리 시간 초과: ' + containerId);
}

function publishDriveFolderViaGraph(folder) {
  var igUserId = getProp('IG_USER_ID', '');
  if (!igUserId) throw new Error('IG_USER_ID가 설정되지 않았습니다.');
  var content = readFolderCaptionAndMedia(folder);
  var caption = content.caption;
  if (!caption && typeof generateCaptionFallbackGAS === 'function') {
    caption = generateCaptionFallbackGAS(folder.getName());
  }

  // 사전 렌더링 폴더(_rendered) 우선 사용
  var mediaFiles = content.images;
  var renderedSub = folder.getFoldersByName('_rendered');
  if (renderedSub.hasNext()) {
    var rf = renderedSub.next().getFiles();
    var renderedList = [];
    while (rf.hasNext()) {
      var item = rf.next();
      if (/\.(jpg|jpeg)$/i.test(item.getName())) renderedList.push(item);
    }
    renderedList.sort(function (a, b) { return a.getName().localeCompare(b.getName(), undefined, { numeric: true }); });
    if (renderedList.length > 0) mediaFiles = renderedList;
  }

  var reelsEnabled = getProp('REELS_ENABLED', 'false') === 'true';
  var tempFiles = [];
  try {
    var creationId = '';
    if (reelsEnabled && content.videos.length > 0) {
      var vFile = content.videos[0];
      vFile.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW);
      tempFiles.push(vFile);
      var videoUrl = 'https://drive.google.com/uc?export=download&confirm=t&id=' + vFile.getId();
      var reelRes = igRequest('post', igUserId + '/media', {
        media_type: 'REELS',
        video_url: videoUrl,
        caption: caption,
        share_to_feed: 'true'
      });
      creationId = reelRes.id;
      waitForIgContainer(creationId, 40);
    } else if (mediaFiles.length === 1) {
      var img = mediaFiles[0];
      img.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW);
      tempFiles.push(img);
      var imageUrl = 'https://lh3.googleusercontent.com/d/' + img.getId() + '=w1080';
      var singleRes = igRequest('post', igUserId + '/media', {
        image_url: imageUrl,
        caption: caption
      });
      creationId = singleRes.id;
      waitForIgContainer(creationId, 20);
    } else if (mediaFiles.length >= 2) {
      var slice = mediaFiles.slice(0, 10);
      var childIds = [];
      slice.forEach(function (f) {
        f.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW);
        tempFiles.push(f);
        var url = 'https://lh3.googleusercontent.com/d/' + f.getId() + '=w1080';
        var child = igRequest('post', igUserId + '/media', {
          image_url: url,
          is_carousel_item: 'true'
        });
        waitForIgContainer(child.id, 20);
        childIds.push(child.id);
      });
      var parent = igRequest('post', igUserId + '/media', {
        media_type: 'CAROUSEL',
        children: childIds.join(','),
        caption: caption
      });
      creationId = parent.id;
      waitForIgContainer(creationId, 25);
    } else {
      throw new Error('게시할 미디어 파일이 없습니다.');
    }

    var pub = igRequest('post', igUserId + '/media_publish', { creation_id: creationId });
    return pub.id;
  } finally {
    tempFiles.forEach(function (f) {
      try {
        f.setSharing(DriveApp.Access.PRIVATE, DriveApp.Permission.NONE);
      } catch (e) {}
    });
  }
}
