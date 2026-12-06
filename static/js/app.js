function byId(id){ return document.getElementById(id); }
function text(id){ return byId(id).value.trim(); }
function toNum(v){ if(!v) return null; const n = Number(v); return Number.isFinite(n) ? n : null; }
const state = { all: [], page: 1, pageSize: 6, user: null, busy: false, plan: null, job: null, timer: null, polling: false, clockOffset: 0, terms: [], analysis: null, recordsLoaded: false, statsBusy: false, statsLoaded: false, countdownTimer: null, clockAnchor: null, sessionEpoch: 0, authAttempt: 0, activeJobId: null, historyJobId: null };
function jobActive(){ return state.job && ["scheduled", "starting", "running", "uploading", "uncertain", "submitted", "awaiting_review"].includes(state.job.state); }
function setLoading(flag){
  state.busy = flag;
  byId("btnLogin").disabled = flag;
  byId("btnLogin").textContent = flag ? "正在处理…" : "登录";
  byId("btnLogout").disabled = flag;
  byId("btnCaptcha").disabled = flag;
  byId("btnHistory").disabled = flag || !state.user;
  byId("termSelect").disabled = flag || !state.user;
  byId("btnPreview").disabled = flag || !state.user || !!jobActive();
  byId("btnPreview").hidden = !!jobActive();
  byId("btnPreview").textContent = state.plan ? "重新选择方案" : "查看跑步方案";
  byId("btnPreview").className = state.plan && !state.plan.blocker ? "btn btn-outline-secondary" : "btn btn-primary";
  byId("btnSubmit").disabled = flag || !state.user || !!jobActive() || !state.plan || !!state.plan.blocker;
  byId("btnSubmit").hidden = !state.plan || !!state.plan.blocker || !!jobActive();
  byId("btnCancel").disabled = flag || !state.job || state.job.state === "uploading";
  ["studentId", "password", "captchaCode"].forEach(id => byId(id).disabled = flag);
  ["targetKm", "durationMin"].forEach(id => byId(id).disabled = flag || !!jobActive());
  byId("runHint").textContent = !state.user ? "先在账户区域登录，就可以查看方案。" : jobActive() ? "关闭页面也会继续。提交后请留意审核结果。" : "不确定怎么选？保持自动即可。";
}
function notice(id, message, kind){
  byId(id).textContent = message || "";
  byId(id).className = "notice" + (kind ? " " + kind : "");
}
function authMessage(message, kind){ notice("authMessage", message, kind); }
function runMessage(message, kind){ notice("runMessage", message, kind); }
function recordMessage(message, kind){ notice("recordMessage", message, kind); }
async function loadStats(force = false){
  if(state.statsBusy || (!force && document.hidden)) return;
  state.statsBusy = true;
  try{
    const res = await fetch("/api/stats", {credentials:"omit", cache:"no-store"});
    const resp = await res.json();
    const stats = resp.stats;
    if(!res.ok || !resp.ok || !stats || ![stats.running_count, stats.submitted_count].every(n => Number.isSafeInteger(n) && n >= 0)) throw new Error("stats unavailable");
    byId("runningCount").textContent = stats.running_count.toLocaleString("zh-CN");
    byId("submittedCount").textContent = stats.submitted_count.toLocaleString("zh-CN");
    byId("statsStatus").textContent = "每 15 秒自动更新";
    state.statsLoaded = true;
  }catch(e){
    byId("statsStatus").textContent = state.statsLoaded ? "更新中断 · 显示上次数据" : "统计暂不可用";
  }finally{ state.statsBusy = false; }
}
function setUser(user){
  state.sessionEpoch += 1;
  state.polling = false;
  state.activeJobId = null;
  state.historyJobId = null;
  state.clockAnchor = null;
  state.clockOffset = 0;
  byId("lastJobPanel").open = false;
  state.user = user || null;
  byId("loginForm").hidden = !!state.user;
  byId("accountInfo").hidden = !state.user;
  byId("authTitle").textContent = state.user ? "我的账户" : "登录后开始";
  byId("accountName").textContent = state.user ? `${state.user.student_name || "同学"} · ${state.user.student_id}` : "";
  state.all = [];
  state.recordsLoaded = false;
  runMessage(""); recordMessage(""); renderReferenceChecks(null);
  state.page = 1;
  state.terms = [];
  state.analysis = null;
  byId("termSelect").innerHTML = '<option value="">本学期</option>';
  byId("termSelect").value = "";
  byId("statusFilter").value = "all";
  byId("recordsScope").textContent = "";
  renderAnalysis();
  state.plan = null;
  state.job = null;
  byId("planInfo").textContent = "";
  byId("planInfo").hidden = true;
  if(state.timer) clearInterval(state.timer);
  state.timer = null;
  renderJob();
  if(state.user){ pollJob(); loadTerms(); state.timer = setInterval(pollJob, 5000); }
  renderRecords();
  setLoading(state.busy);
}
function showCaptcha(image){
  if(typeof image !== "string" || !/^data:image\/(png|jpeg|gif);base64,/.test(image)) return;
  byId("captchaImage").src = image;
  byId("captchaRow").hidden = false;
  byId("captchaCode").required = true;
  byId("captchaCode").value = "";
}
function clearCaptcha(){
  byId("captchaRow").hidden = true;
  byId("captchaCode").required = false;
  byId("captchaCode").value = "";
  byId("captchaImage").removeAttribute("src");
}
function handleError(resp, fallback, show = authMessage){
  if(resp && resp.code === "login_required"){
    setUser(null);
    clearCaptcha();
    byId("password").value = "";
  }
  show(resp && resp.error ? String(resp.error) : fallback, "error");
  if(resp && resp.code === "login_required" && show !== authMessage) authMessage("登录已过期，请重新登录。", "error");
}
async function login(event){
  event.preventDefault();
  if(state.busy) return;
  state.authAttempt += 1;
  const body = {student_id: text("studentId"), password: byId("password").value, captcha_code: text("captchaCode")};
  setLoading(true);
  authMessage("正在连接学校认证服务…");
  try{
    const resp = await postAction("/api/login", body);
    if(resp.ok){
      byId("password").value = "";
      clearCaptcha();
      setUser(resp.user);
      authMessage("登录成功。", "success");
    }else if(resp.code === "captcha_required"){
      showCaptcha(resp.captcha_image);
      authMessage(resp.error);
    }else{
      clearCaptcha();
      byId("password").value = "";
      handleError(resp, "登录失败，请稍后重试。");
    }
  }catch(e){ authMessage("网络连接失败，请稍后重试。", "error"); }
  finally {
    body.password = "";
    setLoading(false);
    if(!byId("captchaRow").hidden) byId("captchaCode").focus();
  }
}
async function refreshCaptcha(){
  setLoading(true);
  try{
    const resp = await postAction("/api/captcha", {});
    if(resp.ok){ showCaptcha(resp.captcha_image); authMessage("验证码已更新，请填写后登录。"); }
    else handleError(resp, "验证码刷新失败。");
  }catch(e){ authMessage("网络连接失败，请稍后重试。", "error"); }
  finally { setLoading(false); }
}
async function logout(){
  state.authAttempt += 1;
  setLoading(true);
  try{
    const resp = await postAction("/api/logout", {});
    if(resp.ok){ setUser(null); clearCaptcha(); byId("password").value = ""; authMessage("已退出登录。"); }
    else handleError(resp, "退出失败，请重试。");
  }catch(e){ authMessage("退出失败，请检查网络后重试。", "error"); }
  finally { setLoading(false); }
}
function escapeHTML(value){
  return String(value == null ? "" : value).replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
}
function parseDateMs(v){
  if(!v) return 0;
  const t = Date.parse(String(v).replace(/-/g, "/"));
  return Number.isFinite(t) ? t : 0;
}
function normalize(v){ return String(v == null ? "" : v).trim(); }
function resolveStatus(r){
  const tip = normalize(r.tip);
  const isValid = normalize(r.isValid == null ? r.isvalid : r.isValid);
  if(/待审核|审核中|未审核/.test(tip)) return { kind: "pending", cls: "pending", text: "待审核" };
  if(isValid === "1" && /只计一次|不计次|不计入/.test(tip)) return {kind:"excluded",cls:"excluded",text:"不计次数"};
  const count = r.validCount == null || normalize(r.validCount)==="" ? null : Number(r.validCount);
  const approved = normalize(r.checkStatus)==="1" || /^(有效|审核有效|审核通过|运动有效)$/.test(tip);
  if(isValid === "1" && count===0 && approved) return {kind:"excluded",cls:"excluded",text:"不计次数"};
  if(isValid === "1" && ((Number.isFinite(count) && count>0) || (count===null && approved))) return { kind: "valid", cls: "valid", text: "已计入" };
  if(isValid === "-1") return { kind: "invalid", cls: "invalid", text: "未通过" };
  return { kind: "pending", cls: "pending", text: "待确认" };
}
function observationTime(value){
  const d = new Date(Number(value)*1000);
  return Number.isFinite(d.getTime()) ? d.toLocaleString("zh-CN", {timeZone:"Asia/Shanghai",hour12:false}) : "--";
}
function auditDetails(audit){
  if(!audit) return "";
  if(!audit.available) return '<p class="hint">暂时无法查看状态变化，以上为学校最新结果。</p>';
  const labels={valid:"已计入",invalid:"未通过",pending:"待审核 / 待确认",excluded:"不计次数"};
  const events=Array.isArray(audit.events)?audit.events:[];
  const lines=events.map(e=>escapeHTML(observationTime(e.observed_at))+" · "+escapeHTML(labels[e.status]||"未知")+(e.tip?" · "+escapeHTML(e.tip):""));
  return '<p class="hint">最近核对：'+escapeHTML(observationTime(audit.last_seen_at))+'</p>'
    +(audit.changed_from_valid?'<p class="tip-row">这条记录曾从「已计入」变为「未通过」。</p>':'')
    +'<p class="hint">'+lines.join('<br>')+'<br>时间为本站查询时间，非学校实际审核时间。</p>';
}
async function postAction(path, body){
  const res = await fetch(path, {
    credentials: "same-origin",
    cache: "no-store",
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  });
  const json = await res.json().catch(() => ({ ok: false, error: "服务暂不可用，请稍后重试。", status: res.status }));
  if(!res.ok && json && typeof json === "object") json.http_status = res.status;
  return json;
}
function renderRecords(){
  const box = byId("records");
  const all = state.all || [];
  const filter = byId("statusFilter").value || "all";
  const rows = filter === "all" ? all : all.filter(r => resolveStatus(r).kind === filter);
  if(!all.length){
    box.innerHTML = '<div class="empty"><span class="empty-mark" aria-hidden="true">↗</span>'+(state.user ? (state.recordsLoaded ? '这个学期还没有跑步记录' : '准备好查看你的跑步记录了吗？') : '你的每一次跑步，都在这里')+'<span>'+(state.user ? (state.recordsLoaded ? '可以切换学期，看看之前的记录' : '选择学期，点击「查询记录」') : '登录后即可查询')+'</span></div>';
    return;
  }
  const total = rows.length;
  const totalPage = Math.max(1, Math.ceil(total / state.pageSize));
  if(state.page < 1) state.page = 1;
  if(state.page > totalPage) state.page = totalPage;
  const start = (state.page - 1) * state.pageSize;
  const end = Math.min(start + state.pageSize, total);
  const pageRows = rows.slice(start, end);
  let valid = 0, pending = 0, invalid = 0, excluded = 0;
  all.forEach(r => {
    const k = resolveStatus(r).kind;
    if(k === "valid") valid++;
    else if(k === "pending") pending++;
    else if(k === "excluded") excluded++;
    else invalid++;
  });
  let html = ''
    + '<div class="stats">'
    +   '<div class="stat valid"><div class="n">'+valid+'</div><div class="k">已计入</div></div>'
    +   '<div class="stat"><div class="n">'+pending+'</div><div class="k">待审核</div></div>'
    +   '<div class="stat invalid"><div class="n">'+(invalid+excluded)+'</div><div class="k">未计入</div></div>'
    + '</div><div class="records">';
  if(!rows.length) html += '<div class="empty">所选学期没有此类记录。</div>';
  pageRows.forEach(r => {
    const st = resolveStatus(r);
    const showReason = st.kind === "invalid" || st.kind === "excluded";
    html += ''
      + '<article class="record">'
      +   '<div class="record-head"><span class="time">'+escapeHTML(String(r.beginTime||"-").slice(0,16))+'</span><span class="status '+st.cls+'">'+escapeHTML(st.text)+'</span></div>'
      +   '<div class="meta">'
      +     '<div class="meta-item"><span class="k">里程</span><span class="v">'+escapeHTML(r.odometer||"0")+' <small>km</small></span></div>'
      +     '<div class="meta-item"><span class="k">时长</span><span class="v">'+escapeHTML(r.activeTime||"--:--:--")+'</span></div>'
      +     '<div class="meta-item"><span class="k">配速 / km</span><span class="v">'+escapeHTML(r.avgPace||"--")+'</span></div>'
      +   '</div>'
      +   (showReason ? '<p class="tip-row">'+escapeHTML(r.tip||"学校未返回具体原因")+'</p>' : '')
      +   '<details class="record-details"><summary>查看详情和审核变化</summary><dl class="detail-grid">'
      +     '<div><dt>开始</dt><dd>'+escapeHTML(r.beginTime||"--")+'</dd></div>'
      +     '<div><dt>结束</dt><dd>'+escapeHTML(r.endTime||"--")+'</dd></div>'
      +     '<div><dt>均速</dt><dd>'+escapeHTML(r.avgSpeed||"--")+' km/h</dd></div>'
      +     '<div><dt>步数</dt><dd>'+escapeHTML(r.stepCount||"--")+'</dd></div>'
      +     '<div><dt>热量</dt><dd>'+escapeHTML(r.calorie||"--")+' kcal</dd></div>'
      +   '</dl>'+(showReason ? '' : '<p class="hint">'+escapeHTML(r.tip||"--")+'</p>')+auditDetails(r.audit)+'</details>'
      + '</article>';
  });
  html += '</div><div class="pager"><div class="pager-info">'+state.page+' / '+totalPage+' 页 · '+total+' 条</div><div class="pager-actions"><button class="pager-btn" onclick="prevPage()" '+(state.page<=1?'disabled':'')+'>上一页</button><button class="pager-btn" onclick="nextPage()" '+(state.page>=totalPage?'disabled':'')+'>下一页</button></div></div>';
  box.innerHTML = html;
}
function updateRecords(resp){
  const rows = resp && resp.records && Array.isArray(resp.records.data) ? resp.records.data : [];
  rows.sort((a, b) => parseDateMs(b.beginTime) - parseDateMs(a.beginTime));
  state.all = rows;
  state.recordsLoaded = true;
  state.page = 1;
  state.analysis = resp.analysis || null;
  byId("recordsScope").textContent = (resp.term ? resp.term.name : "本学期") + ` · 已读取 ${rows.length} 条记录`;
  renderAnalysis();
  renderRecords();
}
async function loadTerms(){
  const epoch = state.sessionEpoch;
  const owner = state.user && state.user.student_id;
  try{
    const res = await fetch("/api/terms", {credentials:"same-origin",cache:"no-store"});
    const resp = await res.json();
    if(epoch !== state.sessionEpoch || !state.user || state.user.student_id !== owner) return;
    if(resp.ok && Array.isArray(resp.terms)){
      state.terms = resp.terms;
      const current = resp.terms.find(t=>t.current);
      const currentValue = current ? String(current.id) : "";
      byId("termSelect").innerHTML = `<option value="${escapeHTML(currentValue)}">本学期</option>` + resp.terms.filter(t=>!t.current).map(t => `<option value="${escapeHTML(t.id)}">${escapeHTML(t.name)}</option>`).join("");
      byId("termSelect").value = currentValue;
      byId("recordsScope").textContent = "";
    }else if(resp.code === "login_required") handleError(resp,"登录已失效。");
    else byId("recordsScope").textContent = "学期列表暂时不可用，可先查询本学期。";
  }catch(e){ if(epoch === state.sessionEpoch && state.user && state.user.student_id === owner) byId("recordsScope").textContent = "学期列表加载失败，可先查询本学期。"; }
}
function renderAnalysis(){
  const box = byId("historyAnalysis"), a = state.analysis;
  box.hidden = !a;
  box.innerHTML = "";
  if(!a){ box.open = false; return; }
  const reasonCount = Array.isArray(a.reasons) ? a.reasons.length : 0;
  let html = '<summary>为什么有些记录没通过？<span>'+(reasonCount ? reasonCount+' 类无效原因' : '查看统计')+'</span></summary><div>';
  if(a.reasons && a.reasons.length){
    html += '<table class="analysis-table"><thead><tr><th>原因</th><th>次数</th></tr></thead><tbody>';
    a.reasons.forEach(r => { html += `<tr><td>${escapeHTML(r.reason)}</td><td>${escapeHTML(r.count)}</td></tr>`; });
    html += '</tbody></table>';
  }else html += '<p class="hint">该学期暂无无效记录。</p>';
  const timing = a.timing || {};
  if(timing.outside_activity_dates || timing.outside_daily_hours){
    html += `<p class="hint">时段不符记录中：活动日期之外 ${Number(timing.outside_activity_dates)||0} 条，日内时段之外 ${Number(timing.outside_daily_hours)||0} 条。</p>`;
  }
  const ranges = a.valid_ranges || {}, parts = [];
  [["odometer","里程","km"],["avgSpeed","均速","km/h"],["stepMinute","步频","步/分钟"]].forEach(([key,label,unit])=>{
    const r = ranges[key];
    if(r) parts.push(`${label} ${escapeHTML(r.min)}–${escapeHTML(r.max)} ${unit}（中位数 ${escapeHTML(r.median)}）`);
  });
  if(parts.length) html += '<p class="hint">已计入记录的范围：'+parts.join('；')+'。仅供对比，不是学校的审核标准。</p>';
  if(a.rules && /^https:\/\/tyxy\.njtech\.edu\.cn\/info\/1175\/\d+\.htm$/.test(a.rules.source)){
    html += `<p class="hint">当学期活动日期：${escapeHTML(a.rules.activity_start)} 至 ${escapeHTML(a.rules.activity_end)}。<a href="${escapeHTML(a.rules.source)}" target="_blank" rel="noopener">学校要求</a></p>`;
  }
  html += '<p class="hint">'+escapeHTML(a.note || '')+'</p>';
  box.innerHTML = html+'</div>';
}
function prevPage(){ state.page -= 1; renderRecords(); }
function nextPage(){ state.page += 1; renderRecords(); }
async function fetchRecords(){
  if(!state.user || state.busy) return;
  setLoading(true);
  try{
    const term = byId("termSelect").value;
    const resp = await postAction("/api/records", term ? {term_id:term} : {});
    if(resp && resp.ok){ updateRecords(resp); recordMessage("记录已更新。", "success"); await pollJob(); }
    else handleError(resp, "查询失败，请再试一次。", recordMessage);
  }catch(e){ recordMessage("网络连接失败，请稍后重试。", "error"); }
  finally { setLoading(false); }
}
function renderReferenceChecks(resp){
  const box = byId("referenceChecks");
  const checks = resp && Array.isArray(resp.reference_checks) ? resp.reference_checks : [];
  box.hidden = !checks.length;
  box.innerHTML = "";
  box.open = false;
  if(!checks.length) return;
  let html = '<summary>查看路线检查结果</summary><p class="hint">这里显示本站选用路线时发现的问题。原记录的审核结果仍以学校显示为准。</p>';
  checks.forEach(c => {
    html += '<article class="record"><div class="record-head"><span class="time">'+escapeHTML(c.date || '日期未知')+'</span><span class="status excluded">'+(c.scope==='history'?'往期':'本学期')+'</span></div>';
    if([c.recorded_km,c.geometry_km,c.deviation_percent].every(Number.isFinite)){
      html += '<div class="meta">'+[["记录里程",c.recorded_km,"km"],["轨迹计算",c.geometry_km,"km"],["相差",c.deviation_percent,"%"]].map(([label,value,unit])=>'<div class="meta-item"><span class="k">'+label+'</span><span class="v">'+escapeHTML(value)+' <small>'+unit+'</small></span></div>').join('')+'</div>';
    }
    html += '<p class="hint">'+escapeHTML(c.reason)+'</p></article>';
  });
  if(Number(resp.checked_count)>checks.length) html += '<p class="hint">已显示最近 '+checks.length+' 条检查结果。</p>';
  box.innerHTML = html;
  box.open = true;
}
async function previewSport(){
  if(!state.user || state.busy) return;
  const p = {target_km: toNum(text("targetKm")), duration_min: toNum(text("durationMin"))};
  if((text("targetKm") && (!p.target_km || p.target_km <= 0)) || (text("durationMin") && (!p.duration_min || p.duration_min <= 0))){
    runMessage("距离和时长应为大于 0 的数字。", "error"); return;
  }
  setLoading(true);
  runMessage("");
  renderReferenceChecks(null);
  state.plan = null;
  byId("planInfo").hidden = false;
  byId("planInfo").textContent = "正在查找可用路线，本学期没有合适的会继续查往期，请稍等…";
  try{
    const resp = await postAction("/api/preview", p);
    if(resp && resp.ok){
      state.plan = resp.plan;
      const v = resp.plan;
      byId("planInfo").textContent = `本次距离 ${v.distance_km} 公里 · 预计 ${formatSeconds(v.duration_sec)}\n参考你在 ${v.reference_date} 的记录${v.reference_scope === "history" ? "（往期）" : ""}`;
      if(v.distance_note) byId("planInfo").textContent += "\n" + v.distance_note;
      if(v.skipped_count > 0) byId("planInfo").textContent += `\n已跳过 ${v.skipped_count} 条不合适的记录，已选用更早的路线。`;
      runMessage(v.blocker || "方案已准备好，点击「开始计时」即可。", v.blocker ? "error" : "success");
    }else{ byId("planInfo").hidden = true; renderReferenceChecks(resp); handleError(resp, "暂时没有找到合适的路线，请稍后再试。", runMessage); }
  }catch(e){ byId("planInfo").textContent = "检查中断，请重试。"; runMessage("网络连接失败，请稍后重试。", "error"); }
  finally { setLoading(false); }
}
function formatSeconds(sec){
  const value = Math.max(0, Math.ceil(sec));
  return `${Math.floor(value/60)} 分 ${String(value%60).padStart(2,"0")} 秒`;
}
function serverNow(){
  return state.clockAnchor ? state.clockAnchor.server + (performance.now() - state.clockAnchor.client)/1000 : Date.now()/1000 + state.clockOffset;
}
function updateCountdown(){
  const j = state.job;
  if(!state.user || !j || j.state !== "running") return;
  const begin = Number(j.begin_at), end = Number(j.end_at);
  if(!Number.isFinite(begin) || !Number.isFinite(end) || end <= begin){
    byId("jobCountdown").textContent = "正在同步计时…";
    byId("jobProgress").value = 0;
    return;
  }
  const now = serverNow();
  const message = end > now ? `剩余 ${formatSeconds(end-now)}` : "计时结束，等待服务器确认…";
  if(byId("jobCountdown").textContent !== message) byId("jobCountdown").textContent = message;
  byId("jobProgress").value = Math.min(100,Math.max(0,(now-begin)/(end-begin)*100));
}
function syncCountdown(){
  const running = !!state.user && !!state.job && state.job.state === "running";
  byId("jobCountdown").hidden = !running;
  if(!running){
    if(state.countdownTimer !== null) clearInterval(state.countdownTimer);
    state.countdownTimer = null;
    byId("jobCountdown").textContent = "";
    return;
  }
  if(state.countdownTimer === null) state.countdownTimer = setInterval(updateCountdown, 1000);
  updateCountdown();
}
function renderJob(){
  const j = state.job;
  if(j && jobActive()) state.activeJobId = j.id;
  const historical = !!j && ["failed", "cancelled", "finished"].includes(j.state) && j.id !== state.activeJobId;
  byId("jobPanel").hidden = !j || historical;
  byId("lastJobPanel").hidden = !historical;
  if(j && jobActive()) byId("planInfo").hidden = true;
  const titles = {scheduled:"已预约", starting:"正在准备", running:"正在计时", uploading:"正在提交", uncertain:"正在确认提交结果", submitted:"提交成功", awaiting_review:"等待学校审核", finished:"审核结果已更新", cancelled:"任务已取消", failed:"本次任务已停止"};
  byId("jobTitle").textContent = j ? titles[j.state] || "当前任务" : "当前任务";
  byId("btnCancel").hidden = !j || !["scheduled", "starting", "running"].includes(j.state);
  byId("jobProgress").hidden = !j || j.state !== "running";
  syncCountdown();
  if(!j){
    byId("jobInfo").textContent = "";
    byId("lastJobInfo").textContent = "";
    return;
  }
  let message = String(j.message || "");
  if(j.state === "awaiting_review" || j.state === "submitted") message = "记录已提交，学校还没有确认是否计入次数。";
  if(j.state === "finished" && j.record){ const verdict = resolveStatus(j.record); message = verdict.text + (j.record.tip ? " · " + j.record.tip : ""); }
  if(j.state === "scheduled") message = '预约开始：'+observationTime(j.scheduled_at)+'（北京时间）\n'+message;
  if(j.state === "running") message = "计时结束后自动提交。关闭页面也会继续。";
  if(j.checked_at) message += '\n最近核对：'+observationTime(j.checked_at);
  if(!historical && ["submitted","awaiting_review","uncertain","finished"].includes(j.state)) message += '\n页面保持登录时每分钟更新；之后可在「我的记录」查看审核变化。';
  if(j.review_error) message += '\n'+j.review_error;
  if(j.record && j.record.audit && j.record.audit.changed_from_valid) message += '\n这条记录曾从已计入变为未通过，请查看学校给出的原因。';
  if(historical){
    if(state.historyJobId !== j.id){ byId("lastJobPanel").open = false; state.historyJobId = j.id; }
    const label = j.state === "failed" ? "已停止" : j.state === "cancelled" ? "已取消" : j.record ? resolveStatus(j.record).text : "已结束";
    byId("lastJobTitle").textContent = "上次任务 · " + label;
    if(j.state === "failed" && /登录.*(?:失效|过期)|凭据.*(?:失效|过期)/.test(String(j.message || ""))){
      message = "该任务当时因创高登录失效而停止，未提交。\n当前已登录，可以重新查看跑步方案。";
    }
    const started = j.begin_at || j.scheduled_at || j.created_at;
    byId("lastJobInfo").textContent = (started ? "任务时间：" + observationTime(started) + "\n" : "") + message;
    byId("jobInfo").textContent = "";
  }else if(byId("jobInfo").textContent !== message){
    byId("jobInfo").textContent = message;
  }
  setLoading(state.busy);
}

async function pollJob(){
  if(!state.user || state.polling) return;
  const owner = state.user.student_id;
  const epoch = state.sessionEpoch;
  state.polling = true;
  try{
    const res = await fetch("/api/job", {credentials:"same-origin",cache:"no-store"});
    const resp = await res.json();
    if(epoch !== state.sessionEpoch || !state.user || state.user.student_id !== owner) return;
    if(resp.ok){
      const lost = jobActive() && !resp.job;
      state.job = resp.job;
      const stamp = resp.server_time;
      if(Number.isFinite(stamp)){
        state.clockAnchor = {server:stamp, client:performance.now()};
        state.clockOffset = stamp - Date.now()/1000;
      }
      renderJob(); setLoading(state.busy);
      if(lost) runMessage("服务器暂未找到原任务，请查询运动记录确认结果。", "error");
    }else handleError(resp, "暂时无法查询计时进度。", runMessage);
  }catch(e){ if(epoch === state.sessionEpoch && state.user && jobActive()) byId("jobInfo").textContent = "暂时无法查询进度，请等待连接恢复，勿重复开始。"; }
  finally{ if(epoch === state.sessionEpoch) state.polling = false; }
}
async function submitSport(){
  if(!state.user || state.busy || !state.plan || state.plan.blocker || jobActive()) return;
  setLoading(true);
  try{
    const resp = await postAction("/api/submit", {preview_id:state.plan.preview_id});
    if(resp.ok){ state.job = resp.job; state.plan = null; renderJob(); runMessage(""); loadStats(); }
    else handleError(resp, "没能开始计时，请重新选择方案。", runMessage);
  }catch(e){ runMessage("开始请求连接中断，正在查询任务状态，请勿重复点击。", "error"); }
  finally{ await pollJob(); setLoading(false); }
}
async function cancelSport(){
  if(!state.user || state.busy) return;
  setLoading(true);
  try{
    const resp = await postAction("/api/job/cancel", {});
    if(resp.ok){ state.job = resp.job; state.plan = null; renderJob(); runMessage(""); loadStats(); }
    else handleError(resp, "取消失败，请刷新任务状态。", runMessage);
  }catch(e){ runMessage("取消结果未确认，请检查网络和任务状态。", "error"); }
  finally{ await pollJob(); setLoading(false); }
}
async function restoreSession(){
  const epoch = state.sessionEpoch, attempt = state.authAttempt;
  const current = () => epoch === state.sessionEpoch && attempt === state.authAttempt;
  try{
    const res = await fetch("/api/session", {credentials: "same-origin", cache: "no-store"});
    const resp = await res.json();
    if(!current()) return;
    if(res.ok && resp.authenticated){ setUser(resp.user); authMessage("已恢复登录状态。", "success"); }
    else if(!res.ok) authMessage("暂时无法恢复登录，可以重新登录。", "error");
  }catch(e){ if(current()) authMessage("暂时无法恢复登录，可以重新登录。", "error"); }
}
byId("loginForm").addEventListener("submit", login);
byId("btnCaptcha").addEventListener("click", refreshCaptcha);
byId("btnLogout").addEventListener("click", logout);
byId("btnHistory").addEventListener("click", fetchRecords);
byId("statusFilter").addEventListener("change", () => { state.page=1; renderRecords(); });
byId("termSelect").addEventListener("change", () => {
  state.all=[]; state.analysis=null; state.page=1; state.recordsLoaded=false; recordMessage("");
  byId("recordsScope").textContent="学期已切换，请查询记录。";
  renderRecords(); renderAnalysis();
});
byId("btnPreview").addEventListener("click", previewSport);
byId("btnSubmit").addEventListener("click", submitSport);
byId("btnCancel").addEventListener("click", cancelSport);
["targetKm","durationMin"].forEach(id => byId(id).addEventListener("input", () => {
  state.plan = null; runMessage(""); renderReferenceChecks(null); byId("planInfo").textContent = ""; byId("planInfo").hidden = true; setLoading(state.busy);
}));
setLoading(false);
restoreSession();
loadStats(true);
setInterval(loadStats, 15000);
document.addEventListener("visibilitychange", () => {
  if(!document.hidden){ updateCountdown(); pollJob(); loadStats(); }
});
