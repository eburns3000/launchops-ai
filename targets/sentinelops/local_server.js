// Runs SentinelOps' real compiled handlers behind the routes its own template declares.
// Stands in for API Gateway on a laptop. Usage: node local_server.js <repo dir> <port>
const http = require('http'), fs = require('fs'), path = require('path');
const [repo, port] = [path.resolve(process.argv[2]), +process.argv[3]];
const tpl = fs.readFileSync(path.join(repo, 'template.yaml'), 'utf8');
const hasAuth = /DefaultAuthorizer:/.test(tpl);
const routes = tpl.split(/\n  (?=\w+:\n    Type: AWS::Serverless::Function)/).slice(1).flatMap((b) => {
  const handler = b.match(/Handler:\s+(\S+)/)[1];
  return b.split(/Type:\s+HttpApi/).slice(1).map((e) => ({ handler, open: /Authorizer:\s+NONE/.test(e), path: e.match(/Path:\s+(\S+)/)[1], method: e.match(/Method:\s+(\S+)/)[1] }));
});
const load = (h) => { const i = h.lastIndexOf('.'); return require(path.join(repo, 'backend', h.slice(0, i)))[h.slice(i + 1)]; };
http.createServer((req, res) => {
  let body = '';
  req.on('data', (d) => (body += d)).on('end', async () => {
    const url = req.url.split('?')[0];
    const send = (c, b) => { res.writeHead(c, { 'content-type': 'application/json' }); res.end(b); };
    for (const r of routes) {
      const m = url.match(new RegExp('^' + r.path.replace(/{(\w+)}/g, '(?<$1>[^/]+)') + '$'));
      if (!m || r.method !== req.method) continue;
      let claims;
      if (hasAuth && !r.open) { // API Gateway checks the token; here "Bearer local:<groups>" plays that part
        const t = (req.headers.authorization || '').match(/^Bearer local:(.*)$/);
        if (!t) return send(401, '{"message":"Unauthorized"}');
        claims = { sub: 'local', token_use: 'id', 'cognito:groups': `[${t[1]}]` };
      }
      const out = await load(r.handler)({ body: body || undefined, pathParameters: { ...m.groups }, headers: req.headers, requestContext: claims ? { authorizer: { jwt: { claims } } } : {} });
      return send(out.statusCode || 200, out.body || '');
    }
    send(404, '{"message":"Not Found"}');
  });
}).listen(port, '127.0.0.1');
