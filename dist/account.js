export class AccountError extends Error {
  constructor(message, status=0, code='unavailable', retryAfter=0) { super(message); this.name='AccountError'; this.status=status; this.code=code; this.retryAfter=retryAfter; }
}

export function validateCredentials(username, password, confirmation) {
  if (!/^[A-Za-z0-9_]{3,24}$/.test(username)) return '用户名请用 3–24 位英文字母、数字或下划线，不区分大小写。';
  if ([...password].length < 10 || [...password].length > 128) return '密码请填写 10–128 个字符。';
  if (confirmation !== undefined && password !== confirmation) return '两次输入的密码不一致。';
  return '';
}

// Server summaries never carry imported HTML. Own full data wins only while signed in.
export function mergeNodes(demos, publicNodes, personal) {
  const result = new Map(demos.map(node=>[node.id,node]));
  for (const node of publicNodes) result.set(node.id,node);
  if (personal) result.set(personal.id,personal);
  return [...result.values()];
}

export function legacyImportCandidate(legacy, serverNode) {
  return legacy && !serverNode ? structuredClone(legacy) : null;
}

export class AccountClient {
  constructor(fetcher=(...args)=>fetch(...args)) {
    this.fetcher=fetcher; this.user=null; this.csrfToken=null; this.node=null; this.epoch=0;
  }
  async request(path, {method='GET',body,csrf=false}={}) {
    const headers={'Accept':'application/json'};
    if (body !== undefined) headers['Content-Type']='application/json';
    if (csrf && this.csrfToken) headers['X-CSRF-Token']=this.csrfToken;
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),30000);
    try {
      let response;
      try { response=await this.fetcher(`/api${path}`,{method,headers,signal:controller.signal,credentials:'same-origin',cache:'no-store',...(body===undefined?{}:{body:JSON.stringify(body)})}); }
      catch { throw new AccountError(controller.signal.aborted?'账号服务响应超时，请稍后重试。':'无法连接账号服务，请检查网络后重试。'); }
      let result;
      try { result=await response.json(); }
      catch { throw new AccountError('账号服务暂时不可用，请稍后重试。',response.status); }
      if (!response.ok) throw new AccountError(result?.error || '操作未成功，请稍后重试。',response.status,result?.code,Number(response.headers?.get?.('Retry-After'))||0);
      return result;
    } finally { clearTimeout(timeout); }
  }
  checkEpoch(epoch) { if(epoch!==this.epoch) throw new AccountError('登录状态已改变，请重新打开后操作。',0,'stale'); }
  applySession(result,epoch) {
    this.checkEpoch(epoch); this.user=result.user; this.csrfToken=result.csrfToken; this.node=result.node;
    return result;
  }
  async refreshSession() { const epoch=++this.epoch; return this.applySession(await this.request('/session'),epoch); }
  async login(username,password) { const epoch=++this.epoch; return this.applySession(await this.request('/auth/login',{method:'POST',body:{username,password}}),epoch); }
  async register(username,password) { const epoch=++this.epoch; return this.applySession(await this.request('/auth/register',{method:'POST',body:{username,password}}),epoch); }
  async changePassword(currentPassword,newPassword) {
    const epoch=++this.epoch;
    return this.applySession(await this.request('/auth/password',{method:'POST',body:{currentPassword,newPassword},csrf:true}),epoch);
  }
  async logout() {
    const epoch=++this.epoch;
    await this.request('/auth/logout',{method:'POST',body:{},csrf:true});this.checkEpoch(epoch);
    this.user=null;this.csrfToken=null;this.node=null;
  }
  async saveNode(node, revision) {
    if (new TextEncoder().encode(JSON.stringify({node,revision})).byteLength > 12*1024*1024) {
      throw new AccountError('内容转为上传数据后超过 12 MiB，请缩小 HTML 文件。',413,'too_large');
    }
    const epoch=this.epoch;
    const result=await this.request('/me/node',{method:'PUT',body:{node,revision},csrf:true});
    this.checkEpoch(epoch);this.node=result.node;return result.node;
  }
  listNodes() { return this.request('/nodes'); }
  getNode(id) { return this.request(`/nodes/${encodeURIComponent(id)}`); }
}
