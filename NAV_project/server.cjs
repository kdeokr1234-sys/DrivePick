// 길안내 예제 서버 — 기존 백엔드에 붙일 때는 아래 세 경로만 같은 방식으로 연결하면 됨.
// node server.cjs → http://127.0.0.1:8789 (로컬에서만 수신)
const http = require('node:http'), nav = require('./nav.js')();
const ROUTES = { '/api/nav/start': nav.start, '/api/nav/update': nav.update, '/api/nav/end': nav.end };

const server = http.createServer(async (req, res) => {
  const send = (status, data) => { res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' }); res.end(JSON.stringify(data)); };
  const fn = req.method === 'POST' && ROUTES[req.url];
  if (!fn) return send(404, { error: 'POST /api/nav/start | /api/nav/update | /api/nav/end' });
  try {
    let body = ''; req.setEncoding('utf8');
    for await (const part of req) { body += part; if (body.length > 3000000) return send(413, { error: 'payload too large' }); }
    send(200, fn(JSON.parse(body), { owner: null }));   // 운영: { owner: 로그인 사용자 id } (본문 값은 쓰지 말 것)
  } catch (e) { if (!e.status && !(e instanceof SyntaxError)) console.error(e); send(e.status || (e instanceof SyntaxError ? 400 : 500), { error: e.status || e instanceof SyntaxError ? e.message : '서버 오류' }); }
});
if (require.main === module) server.listen(Number(process.env.PORT || 8789), '127.0.0.1', () => console.log('http://127.0.0.1:' + server.address().port));
module.exports = server;
