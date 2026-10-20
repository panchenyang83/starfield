import test from 'node:test';
import assert from 'node:assert/strict';
import { AccountClient, mergeNodes, legacyImportCandidate, validateCredentials } from '../dist/account.js';

const response = (status, body) => ({ ok: status >= 200 && status < 300, status, json: async () => body });
const session = {user:{id:'owner-1',username:'stargazer'},csrfToken:'csrf-one',node:{id:'user-1',revision:2}};

test('username and password validation agrees with registration limits and confirmation', () => {
  assert.equal(validateCredentials('STar_1', 'a long password', 'a long password'), '');
  assert.match(validateCredentials('星星', 'a long password', 'a long password'), /用户名/);
  assert.match(validateCredentials('star', 'short', 'short'), /密码/);
  assert.match(validateCredentials('star', 'a long password', 'different password'), /一致/);
});

test('API requests send JSON and current CSRF without exposing credentials in a URL', async () => {
  const calls=[];
  const client=new AccountClient(async (url,options)=>{calls.push({url,options});return response(200,session);});
  await client.login('stargazer','a long password');
  await client.changePassword('a long password','another long password');
  assert.equal(calls[0].url,'/api/auth/login');
  assert.equal(calls[0].options.credentials,'same-origin');
  assert.equal(calls[1].options.headers['X-CSRF-Token'],'csrf-one');
  assert.equal(JSON.parse(calls[1].options.body).newPassword,'another long password');
});

test('a rejected save preserves the known server version and surfaces the conflict', async () => {
  const client=new AccountClient(async (url)=>url==='/api/session'?response(200,session):response(409,{error:'星系已在其他页面更新',code:'conflict'}));
  await client.refreshSession();
  await assert.rejects(client.saveNode({name:'draft'},2),error=>error.status===409 && error.code==='conflict');
  assert.equal(client.node,session.node);
});

test('a rejected current password keeps the existing signed-in account and CSRF token', async () => {
  const client=new AccountClient(async url=>url==='/api/session'?response(200,session):response(401,{error:'当前密码不正确',code:'credentials'}));
  await client.refreshSession();
  await assert.rejects(client.changePassword('wrong password','another long password'),error=>error.code==='credentials');
  assert.equal(client.user,session.user);
  assert.equal(client.csrfToken,'csrf-one');
});

test('a stale startup session cannot restore a logged-out user', async () => {
  let complete;
  const client=new AccountClient(async (url)=>url==='/api/session'?new Promise(resolve=>complete=()=>resolve(response(200,session))):response(200,{ok:true}));
  const startup=client.refreshSession();
  await client.logout();
  complete();
  await assert.rejects(startup,error=>error.code==='stale');
  assert.equal(client.user,null);
  assert.equal(client.csrfToken,null);
});

test('a save response cannot reattach a node after the session changes', async () => {
  let finish;
  const client=new AccountClient(async (url)=>url==='/api/session'?response(200,session):url==='/api/me/node'?new Promise(resolve=>finish=()=>resolve(response(200,{node:{id:'user-1',revision:3}}))):response(200,{ok:true}));
  await client.refreshSession();
  const save=client.saveNode({name:'draft'},2);
  await client.logout();finish();
  await assert.rejects(save,error=>error.code==='stale');
  assert.equal(client.node,null);
});

test('server save adopts canonical node identity and next revision', async () => {
  const node={id:'user-canonical',revision:1};let saved;
  const client=new AccountClient(async (url,options)=>url==='/api/session'?response(200,{...session,node:null}):(saved=JSON.parse(options.body),response(200,{node})));
  await client.refreshSession();
  await client.saveNode({id:'personal',name:'draft'},null);
  assert.equal(saved.revision,null);
  assert.equal(client.node,node);
});

test('network and non-JSON proxy failures produce a useful error without a local save', async () => {
  const client=new AccountClient(async()=>{throw new TypeError('offline');});
  await assert.rejects(client.refreshSession(),/无法连接账号服务/);
  const proxy=new AccountClient(async()=>({ok:false,status:502,json:async()=>{throw new Error();}}));
  await assert.rejects(proxy.refreshSession(),/账号服务暂时不可用/);
});

test('public merge deduplicates own node and replaces own full content with public summary on logout', () => {
  const demos=[{id:'demo'}],summary={id:'user-1',children:[{hasHtml:true}]},own={id:'user-1',children:[{html:'private draft'}]};
  assert.deepEqual(mergeNodes(demos,[summary],own),[demos[0],own]);
  assert.deepEqual(mergeNodes(demos,[summary],null),[demos[0],summary]);
});

test('legacy import only yields a copy when the account has no node; never mutates the stored source', () => {
  const legacy={id:'personal',children:[{html:'<h1>旧内容</h1>'}]};
  const candidate=legacyImportCandidate(legacy,null);
  candidate.children[0].html='changed';
  assert.equal(legacy.children[0].html,'<h1>旧内容</h1>');
  assert.equal(legacyImportCandidate(legacy,{id:'server-node'}),null);
});

test('escaping-heavy HTML is rejected before uploading if encoded JSON exceeds the 12 MiB limit', async () => {
  let calls=0;
  const client=new AccountClient(async()=>{calls++;return response(200,{});});
  const html='\u0000'.repeat(2*1024*1024);
  await assert.rejects(client.saveNode({children:[{html}]},null),/上传数据后超过 12 MiB/);
  assert.equal(calls,0);
});
