"""Verify native forwarding through HTTP authorization, queue, SSH and actual kernel rules."""
import json,time,urllib.request,urllib.parse,subprocess
base="http://127.0.0.1:8000"
payload=urllib.parse.urlencode({"username":"admin@example.invalid","password":"ci_test_password_123"}).encode()
with urllib.request.urlopen(urllib.request.Request(base+"/api/token",data=payload)) as r: token=json.load(r)["access_token"]
def gql(query,variables=None,fail=False):
 req=urllib.request.Request(base+"/api/graphql",data=json.dumps({"query":query,"variables":variables or {}}).encode(),headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"})
 with urllib.request.urlopen(req,timeout=30) as r: result=json.load(r)
 if fail: assert result.get("errors"),result; return result
 assert not result.get("errors"),result
 return result["data"]
sid=next(s["id"] for s in gql("{servers{id name}}")["servers"] if s["name"]=="CI SSH target")
gql("mutation($s:Int!){addPort(serverId:$s,num:18095)}",{"s":sid})
pid=gql("query($s:Int!){port(serverId:$s,num:18095){id}}",{"s":sid})["port"]["id"]
mutation="mutation($p:Int!,$host:String!,$port:Int!){configureNativeForward(portId:$p,remoteAddress:$host,remotePort:$port,protocol:\"TCP\")}"
gql(mutation,{"p":pid,"host":"invalid;echo bad","port":80},fail=True)
gql(mutation,{"p":pid,"host":"192.0.2.10","port":0},fail=True)
result=gql(mutation,{"p":pid,"host":"192.0.2.10","port":18096})["configureNativeForward"]
assert result["status"]=="queued" and result["taskId"],result
deadline=time.monotonic()+240
while time.monotonic()<deadline:
 rule=gql("query($p:Int!){portForwardRule(portId:$p){status config}}",{"p":pid})["portForwardRule"]
 assert rule["status"] not in ("failed","canceled","timeout"),rule
 if rule["status"]=="successful":break
 time.sleep(2)
else:raise AssertionError(rule)
def worker(code):
 subprocess.run(["docker","compose","-f","docker-compose.yml","-f","ci-compose.yml","exec","-T","worker","python","-c",code],check=True)
worker("from tasks.utils.connect import connect;\nwith connect("+str(sid)+") as conn:\n output=conn.sudo('iptables -t nat -S',hide=True).stdout; assert 'FORWARD 18095->192.0.2.10:18096' in output, output")
worker("from tasks.iptables import iptables_runner; iptables_runner.call_local(port_id="+str(pid)+",server_id="+str(sid)+",local_port=18095,remote_address='192.0.2.10',forward_type=None)")
worker("from tasks.utils.connect import connect;\nwith connect("+str(sid)+") as conn:\n output=conn.sudo('iptables -t nat -S',hide=True).stdout; assert '18095->' not in output, output")
gql("mutation($p:Int!){deletePort(id:$p)}",{"p":pid})
print("PASS: native forwarding API validation, queued SSH installation, actual NAT rules and cleanup")
