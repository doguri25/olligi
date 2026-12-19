/**
 * PC 오프라인 시 GAS 측 캡션 생성 보조 (Gemini API 키가 Script Properties에 있을 때 동작).
 */
function generateCaptionFallbackGAS(folderName) {
  var geminiKey = getProp('GEMINI_API_KEY', '');
  if (!geminiKey) {
    return folderName + '\n\n#올리기도우미';
  }
  var endpoint = 'https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key=' + encodeURIComponent(geminiKey);
  var body = {
    contents: [{
      parts: [{
        text: '다음 주제를 바탕으로 인스타그램 캡션과 해시태그 8개를 한국어로 자연스럽게 작성하세요. 마크다운 기호 없이 순수 텍스트만 출력하세요.\n주제: ' + folderName
      }]
    }]
  };
  var resp = UrlFetchApp.fetch(endpoint, {
    method: 'post',
    contentType: 'application/json',
    payload: JSON.stringify(body),
    muteHttpExceptions: true
  });
  if (resp.getResponseCode() >= 400) {
    return folderName + '\n\n#올리기도우미';
  }
  var data = JSON.parse(resp.getContentText());
  var text = (((data.candidates || [])[0] || {}).content || {}).parts || [];
  var out = text.map(function (p) { return p.text || ''; }).join('').trim();
  return out ? out.slice(0, 2200) : folderName;
}
