"""Local stand-in for the Messages API. It enforces the documented Sonnet 5.6 rules; it is NOT the real service."""
import json,sys,os,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
RETIRED={'claude-sonnet-4-20250514','claude-sonnet-4-5-20250929','claude-sonnet-4-5'}
KNOWN={'claude-sonnet-5-6','claude-haiku-5-5','claude-haiku-4-5-20251001'}
STATE={'reply':{},'stop':'end_turn','log':[]}
class H(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def out(self,c,o):
        b=json.dumps(o).encode(); self.send_response(c); self.send_header('content-type','application/json'); self.send_header('content-length',str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        r=json.loads(self.rfile.read(int(self.headers['content-length'])))
        if self.path=='/_set': STATE.update(r); return self.out(200,{})
        STATE['log'].append(r); m=r.get('model')
        if m in RETIRED or m not in KNOWN: return self.out(404,{'type':'error','error':{'type':'not_found_error','message':'model: '+str(m)}})
        if m=='claude-sonnet-5-6':
            bad=[k for k in('temperature','top_p','top_k') if k in r]
            if bad or r.get('thinking',{}).get('type') in('enabled','disabled','between_tools') or r['messages'][-1]['role']!='user' or r.get('max_tokens',0)<1:
                return self.out(400,{'type':'error','error':{'type':'invalid_request_error','message':'unsupported '+str(bad)}})
        c=[{'type':'thinking','thinking':'','signature':'x'}]
        if STATE['stop']=='end_turn': c.append({'type':'text','text':json.dumps(STATE['reply'])})
        self.out(200,{'id':'msg_mock00000001','type':'message','role':'assistant','model':m,'content':c,'stop_reason':STATE['stop'],'stop_sequence':None,'usage':{'input_tokens':10,'output_tokens':10}})
if __name__=='__main__': ThreadingHTTPServer(('127.0.0.1',int(sys.argv[1])),H).serve_forever()
