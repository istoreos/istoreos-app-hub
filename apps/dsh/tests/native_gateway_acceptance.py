"""LAN-side authentication/proxy contract. Secrets stay in process memory."""
import hashlib, http.client, json, os, re, socket, subprocess, sys, urllib.parse

host=sys.argv[1]
port=int(os.environ.get('DSH_TEST_PORT','13080'))
ssh_port=os.environ.get('DSH_TEST_SSH_PORT','22')
authority=f"{host}:{port}"
origin="http://"+authority
def ssh(command):
    return subprocess.check_output(["ssh","-p",ssh_port,"-o","BatchMode=yes",f"root@{host}",command],text=True).strip()
key=ssh("cat /etc/dsh/admin.key")
token=json.loads(ssh("base=$(uci -q get 'dsh.@main[0].native_base_dir'); cat \"$base/data/.dsh/native-launch.json\""))["token"]
checks=[]
def request(path="/",method="GET",headers=None,body=None):
    connection=http.client.HTTPConnection(host,port,timeout=10)
    connection.request(method,path,body=body,headers=headers or {})
    response=connection.getresponse()
    data=response.read(); result=(response.status,response.getheaders(),data)
    connection.close()
    assert token.encode() not in data and key.encode() not in data,"Secret in response"
    assert not any(token in value or key in value for _,value in result[1]),"Secret in headers"
    return result
def check(name,value):
    assert value,name
    checks.append(name)
status,headers,body=request()
check("unauthenticated_root",status==401)
csrf=re.search(rb'name="csrf" value="([^"]+)"',body)[1].decode()
csrf_cookie=next(v.split(';')[0] for n,v in headers if n.lower()=="set-cookie")
check("foreign_host",request(headers={"Host":"evil.example:13080"})[0]==403)
check("foreign_origin",request(headers={"Origin":"http://evil.example"})[0]==403)
check("foreign_iframe",request(headers={"Sec-Fetch-Dest":"iframe","Sec-Fetch-Site":"cross-site"})[0]==403)
check("device_iframe",request(headers={"Sec-Fetch-Dest":"iframe","Sec-Fetch-Site":"same-site"})[0]==401)
check("internal_token_route",request("/?token="+token)[0]==403)
body=urllib.parse.urlencode({"csrf":csrf,"key":"wrong-key"})
auth_headers={"Cookie":csrf_cookie,"Origin":origin,"Content-Type":"application/x-www-form-urlencoded"}
check("wrong_key",request("/_dsh/login","POST",auth_headers,body)[0]==401)
check("missing_origin",request("/_dsh/login","POST",{"Cookie":csrf_cookie},body)[0]==403)
csrf_status,_,csrf_body=request("/_dsh/login","POST",{"Origin":origin},body)
check("csrf",csrf_status==403)
check("csrf_recovery_link",b'href="/"' in csrf_body and b'Reload sign-in' in csrf_body)
body=urllib.parse.urlencode({"csrf":csrf,"key":key})
status,headers,_=request("/_dsh/login","POST",auth_headers,body)
cookie=next(v.split(';')[0] for n,v in headers if n.lower()=="set-cookie" and "_csrf=" not in v)
check("login",status==303 and any(n.lower()=="location" and v=="/" for n,v in headers))
check("cookie_flags",any("HttpOnly" in v and "SameSite=Strict" in v for n,v in headers if n.lower()=="set-cookie"))
status,_,html=request(headers={"Cookie":cookie})
check("authenticated_root",status==200)
urls=[]
for tag in re.findall(rb'<(?:script|link|img)\b[^>]*>',html,re.I):
    match=re.search(rb'(?:src|href)=["\x27]([^"\x27]+)["\x27]',tag)
    if match:
        url=urllib.parse.urljoin(origin,match[1].decode().replace('&amp;','&'))
        parsed=urllib.parse.urlparse(url)
        if parsed.netloc==authority and parsed.path!='/':urls.append(parsed.path+('?' + parsed.query if parsed.query else ''))
for url in set(urls):
    check("asset_"+hashlib.sha256(url.encode()).hexdigest()[:8],request(url,headers={"Cookie":cookie})[0]==200)
check("assets_present",len(set(urls))>=3)
check("unauthenticated_asset",request(urls[0])[0]==401)
def websocket(auth=True,ws_origin=origin):
    with socket.create_connection((host,port),timeout=10) as stream:
        headers=[f"GET /api/remote.mux HTTP/1.1",f"Host: {authority}","Connection: Upgrade","Upgrade: websocket","Sec-WebSocket-Version: 13","Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ=="]
        if auth:headers.append("Cookie: "+cookie)
        if ws_origin:headers.append("Origin: "+ws_origin)
        stream.sendall(("\r\n".join(headers)+"\r\n\r\n").encode())
        return int(stream.recv(4096).split(b" ")[1])
check("unauthenticated_websocket",websocket(False)==401)
check("foreign_origin_websocket",websocket(ws_origin="http://evil.example")==403)
check("missing_origin_websocket",websocket(ws_origin=None)==403)
check("authenticated_websocket",websocket()==101)
check("authenticated_foreign_origin",request(headers={"Cookie":cookie,"Origin":"http://evil.example"})[0]==403)
check("key_root_600",ssh("stat -c '%u:%a' /etc/dsh/admin.key")=="0:600")
check("key_not_in_uci",key not in ssh("uci export dsh"))
check("token_not_in_logs",token not in ssh("logread -e 'DSH Native'"))
print(json.dumps({"schema_version":1,"host":host,"passed":len(checks),"checks":checks,"assets":len(set(urls)),"websocket":101}))
