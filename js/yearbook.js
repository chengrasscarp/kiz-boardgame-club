/* ===== 年度总结页（年份随数据自动生成，?year= 切换） =====
   2026-12-17 草鱼定：成员卡仅含当年有出场者；入口在主导航。
   2026-12-21 草鱼定：年份列表与默认年份由数据中对局日期推导，不再硬编码（有 2027 年对局即自动出现并默认展示）。
   全部数据由 js/data.js 在前端聚合，不改 generate_data.py、无需重跑生成器。 */

var YB_MIN_YEAR = '2025'; // 最早支持的年份（2024 全年仅 4 场，不做）；此后所有有对局的年份自动纳入

// 从 data.plays 的 playDateYmd 推导可用年份列表（升序、去重、仅保留 >= YB_MIN_YEAR）
function ybGetYears(data) {
  var years = [];                        // 收集到的年份字符串
  var plays = (data && data.plays) || []; // 全部对局（缺失时按空数组处理）
  for (var i = 0; i < plays.length; i++) { // 遍历每场对局
    var ymd = String(plays[i].playDateYmd || ''); // 统一转字符串（数据源里是数字）
    var y = ymd.slice(0, 4);             // 取前 4 位作为年份
    if (y.length !== 4 || y < YB_MIN_YEAR) continue; // 非法年份或早于起始年则跳过
    if (years.indexOf(y) === -1) years.push(y); // 去重后加入列表
  }
  years.sort();                          // 升序排列，末项即最新对局年份
  if (!years.length) years.push(YB_MIN_YEAR); // 兜底：无任何对局时至少保留起始年
  return years;                          // 返回可用年份（升序）
}

// 从 URL 读 ?year=；非法/缺省回落到最新年份（years 末项）
function ybPickYear(years) {
  var y = new URLSearchParams(window.location.search).get('year'); // 读取查询参数 year
  return years.indexOf(y) !== -1 ? y : years[years.length - 1]; // 在列表内用所选年份，否则用最新年
}

// 20260107 → 2026-01-07；长度不符则原样返回
function ybFmtYmd(ymd) {
  var s = String(ymd || '');
  return s.length === 8 ? s.slice(0, 4) + '-' + s.slice(4, 6) + '-' + s.slice(6, 8) : s;
}

// 年度排名行：复用排行榜的 .leaderboard-row/.leaderboard-bar 样式
// rank 前三自动套金银铜序号色（style.css 的 nth-child 规则）
function ybRankRow(rank, name, valueText, pct) {
  return '<div class="leaderboard-row">' +
    '<span class="leaderboard-bar" style="width:' + pct + '%"></span>' +         // 极淡比例条，宽 = 数值/榜首
    '<span class="leaderboard-rank' + (rank <= 3 ? ' top' : '') + '">' + rank + '</span>' +
    '<span class="leaderboard-name">' + escapeHtml(name) + '</span>' +
    '<span class="leaderboard-value">' + escapeHtml(valueText) + '</span>' +
    '</div>';
}

function renderYearbook() {
  var data = requireData('yearbook'); // 加载失败会把错误写进 #yearbook
  if (!data) return;

  var ybYears = ybGetYears(data);     // 数据覆盖的年份列表（升序，末项 = 最新对局年）
  var year = ybPickYear(ybYears);     // 当前展示年份（缺省 = 最新对局年份）

  // ---- 年份切换 + 标题 / 副标题 / 成员说明 随年份更新 ----
  document.title = year + ' 年度总结 - KIZ桌游协会';
  var yEl = document.getElementById('ybYear');
  if (yEl) yEl.textContent = year;
  var subEl = document.getElementById('ybSubtitle');
  if (subEl) subEl.textContent = year + ' 年 1 月 1 日 – 12 月 31 日的协会对局';
  var noteEl = document.getElementById('ybMemberNote');
  if (noteEl) noteEl.textContent = '仅包含 ' + year + ' 年有出场记录的成员，按年度场次排序';
  var swEl = document.getElementById('ybYearSwitch');
  if (swEl) {
    var swHtml = '';
    for (var yi = 0; yi < ybYears.length; yi++) { // 按数据推导出的年份渲染切换按钮
      var yv = ybYears[yi];             // 当前遍历的年份
      var isCur = yv === year;
      swHtml += '<a class="heat-year-btn' + (isCur ? ' active' : '') + '" href="yearbook.html?year=' + yv + '"' +
        (isCur ? ' aria-current="page"' : '') + '>' + yv + ' 年</a>'; // 独立链接：可复制分享、可后退
    }
    swEl.innerHTML = swHtml;
  }

  var allPlayers = data.players || [];
  var allGames = data.games || [];
  var allLocations = data.locations || [];
  var allPlays = data.plays || [];

  // ---- 索引表 ----
  var pById = {}, gById = {}, lById = {}, memberIds = {};
  var pi, gi, li;
  for (pi = 0; pi < allPlayers.length; pi++) { pById[allPlayers[pi].id] = allPlayers[pi]; memberIds[allPlayers[pi].id] = true; }
  for (gi = 0; gi < allGames.length; gi++) gById[allGames[gi].id] = allGames[gi];
  for (li = 0; li < allLocations.length; li++) lById[allLocations[li].id] = allLocations[li];

  // 名称解析（找不到时用占位，避免 undefined 进入 DOM）
  function pname(id) { var p = pById[id]; return p ? p.name : '未知成员'; }
  function gname(id) { var g = gById[id]; return g ? g.name : '未知游戏'; }
  function lname(id) { var l = lById[id]; return l ? l.name : '未知地点'; }

  // ---- 所选年份聚合：场次 / 月份 / 游戏 / 地点 / 成员数据 ----
  var plays = [];                           // 仅所选年份对局
  var monthCnt = [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0];
  var gameCnt = {};                         // gid → 场次
  var locCnt = {};                          // lid → 场次
  var mPlays = {}, mWins = {};              // pid → 年度场次 / 胜场（仅成员）
  var pg = {};                              // pid → { gid: { plays, wins } } 年度每游戏战绩
  var i, j, k;

  for (i = 0; i < allPlays.length; i++) {
    var p = allPlays[i];
    var ymd = String(p.playDateYmd || '');
    if (ymd.slice(0, 4) !== year) continue;      // 只收所选年份
    plays.push(p);
    gameCnt[p.gameRefId] = (gameCnt[p.gameRefId] || 0) + 1;
    locCnt[p.locationRefId] = (locCnt[p.locationRefId] || 0) + 1;
    var mm = parseInt(ymd.slice(4, 6), 10) || 0;
    if (mm >= 1 && mm <= 12) monthCnt[mm - 1]++;    // 1–12 月分布

    var scores = p.playerScores || [];
    for (j = 0; j < scores.length; j++) {
      var sc = scores[j];
      var pid = sc.playerRefId;
      if (!memberIds[pid]) continue;                // 过滤 BGA 伪玩家（负 id）与匿名 id 20：成员统计只算 data.players
      mPlays[pid] = (mPlays[pid] || 0) + 1;
      if (sc.winner) mWins[pid] = (mWins[pid] || 0) + 1;
      var mp = pg[pid] || (pg[pid] = {});
      var ge = mp[p.gameRefId] || (mp[p.gameRefId] = { plays: 0, wins: 0 });
      ge.plays++;
      if (sc.winner) ge.wins++;
    }
  }

  // ---- 每位成员对每款游戏的「历史首次出场日期」（用于判断所选年份新尝试款数）----
  var firstPlay = {};                               // pid → { gid: ymd }
  for (i = 0; i < allPlays.length; i++) {
    var ap = allPlays[i];
    var aymd = String(ap.playDateYmd || '');
    var asc = ap.playerScores || [];
    for (j = 0; j < asc.length; j++) {
      var apid = asc[j].playerRefId;
      if (!memberIds[apid]) continue;               // 仅成员
      var fpm = firstPlay[apid] || (firstPlay[apid] = {});
      if (!fpm[ap.gameRefId] || aymd < fpm[ap.gameRefId]) fpm[ap.gameRefId] = aymd; // 取最早日期
    }
  }

  // ---- 所选年份有出场的成员列表（按场次降序，同场次按 id 升序）----
  var activeIds = [];
  for (k in mPlays) activeIds.push(Number(k));
  activeIds.sort(function (a, b) { return (mPlays[b] - mPlays[a]) || (a - b); });

  // ---- 所选年份成员两两同场次数（仅成员；用于成员卡「最佳搭子」）----
  var pairCnt = {};                                 // '小id:大id' → 同场次数
  for (i = 0; i < plays.length; i++) {
    var pids = [];
    var psc = plays[i].playerScores || [];
    for (j = 0; j < psc.length; j++) {
      var qid = psc[j].playerRefId;
      if (memberIds[qid] && pids.indexOf(qid) === -1) pids.push(qid); // 去重后只留成员
    }
    for (j = 0; j < pids.length; j++) {
      for (var j2 = j + 1; j2 < pids.length; j2++) {
        var pk = pids[j] < pids[j2] ? pids[j] + ':' + pids[j2] : pids[j2] + ':' + pids[j];
        pairCnt[pk] = (pairCnt[pk] || 0) + 1;
      }
    }
  }
  var mateBest = {};                                // pid → { id, n }
  for (var pk in pairCnt) {
    var ab = pk.split(':');
    var ma = Number(ab[0]), mb2 = Number(ab[1]), mn = pairCnt[pk];
    if (!mateBest[ma] || mn > mateBest[ma].n) mateBest[ma] = { id: mb2, n: mn };
    if (!mateBest[mb2] || mn > mateBest[mb2].n) mateBest[mb2] = { id: ma, n: mn };
  }

  // ========== 1) 年度总览 ==========
  var summaryEl = document.getElementById('ybSummary');
  if (summaryEl) {
    var avgMonth = plays.length ? (plays.length / 12).toFixed(1) : '0.0'; // 月均（保留 1 位）
    summaryEl.innerHTML =
      '<div class="stat-item"><div class="stat-number">' + plays.length + '</div><div class="stat-label">对局场次</div></div>' +
      '<div class="stat-item"><div class="stat-number">' + activeIds.length + '</div><div class="stat-label">参与成员</div></div>' +
      '<div class="stat-item"><div class="stat-number">' + Object.keys(gameCnt).length + '</div><div class="stat-label">游戏款数</div></div>' +
      '<div class="stat-item"><div class="stat-number">' + Object.keys(locCnt).length + '</div><div class="stat-label">活动地点</div></div>' +
      '<div class="stat-item"><div class="stat-number">' + avgMonth + '</div><div class="stat-label">月均对局</div></div>';
  }

  // ========== 2) 月度对局（CSS 柱状）==========
  var monthsEl = document.getElementById('ybMonths');
  if (monthsEl) {
    var maxM = Math.max.apply(null, monthCnt);
    if (maxM <= 0) maxM = 1;                        // 无数据时避免除零
    var mHtml = '';
    for (var m = 0; m < 12; m++) {
      var hPct = Math.round(monthCnt[m] / maxM * 100);
      var peakCls = (monthCnt[m] === maxM && monthCnt[m] > 0) ? ' peak' : ''; // 最高月用主色
      mHtml += '<div class="yb-month">' +
        '<div class="yb-month-track">' +
          '<div class="yb-month-bar' + peakCls + '" style="height:' + hPct + '%" title="' + (m + 1) + ' 月 ' + monthCnt[m] + ' 场"></div>' +
        '</div>' +
        '<div class="yb-month-val">' + monthCnt[m] + '</div>' +       // 该月场次
        '<div class="yb-month-label">' + (m + 1) + '月</div>' +
        '</div>';
    }
    monthsEl.innerHTML = mHtml;
  }

  // ========== 3) 年度榜单（Top 游戏 / 成员 / 地点）==========
  // 通用：按计数降序取前 N，比例条相对榜首
  function topIds(countObj, n) {
    var ids = [];
    for (var t in countObj) ids.push(Number(t));
    ids.sort(function (a, b) { return (countObj[b] - countObj[a]) || (a - b); });
    return ids.slice(0, n);
  }

  var topGamesEl = document.getElementById('ybTopGames');
  if (topGamesEl) {
    var tG = topIds(gameCnt, 5);
    var maxG = tG.length ? gameCnt[tG[0]] : 1;
    var hG = '';
    for (i = 0; i < tG.length; i++) {
      hG += ybRankRow(i + 1, gname(tG[i]), gameCnt[tG[i]] + ' 场', Math.round(gameCnt[tG[i]] / maxG * 100));
    }
    topGamesEl.innerHTML = hG || '<div class="leaderboard-row"><span class="leaderboard-name">今年暂无数据</span></div>';
  }

  var topMembersEl = document.getElementById('ybTopMembers');
  if (topMembersEl) {
    var tM = activeIds.slice(0, 5);
    var maxP = tM.length ? mPlays[tM[0]] : 1;
    var hM = '';
    for (i = 0; i < tM.length; i++) {
      hM += ybRankRow(i + 1, pname(tM[i]), mPlays[tM[i]] + ' 场', Math.round(mPlays[tM[i]] / maxP * 100));
    }
    topMembersEl.innerHTML = hM || '<div class="leaderboard-row"><span class="leaderboard-name">今年暂无数据</span></div>';
  }

  var topLocEl = document.getElementById('ybTopLocations');
  if (topLocEl) {
    var tL = topIds(locCnt, 3);
    var maxL = tL.length ? locCnt[tL[0]] : 1;
    var hL = '';
    for (i = 0; i < tL.length; i++) {
      hL += ybRankRow(i + 1, lname(tL[i]), locCnt[tL[i]] + ' 场', Math.round(locCnt[tL[i]] / maxL * 100));
    }
    topLocEl.innerHTML = hL || '<div class="leaderboard-row"><span class="leaderboard-name">今年暂无数据</span></div>';
  }

  // ========== 4) 年度纪录（仅所选年份）==========
  var recs = [];
  // 最长/最短单局：只统计有 durationMin 的所选年份对局
  var rLong = null, rShort = null;
  for (i = 0; i < plays.length; i++) {
    var dm = plays[i].durationMin;
    if (!dm || dm <= 0) continue;
    if (!rLong || dm > rLong.dm) rLong = { dm: dm, p: plays[i] };
    if (!rShort || dm < rShort.dm) rShort = { dm: dm, p: plays[i] };
  }
  if (rLong) recs.push({ label: '最长单局', value: rLong.dm + ' 分钟', detail: gname(rLong.p.gameRefId) + ' · ' + ybFmtYmd(rLong.p.playDateYmd) });
  if (rShort) recs.push({ label: '最短单局', value: rShort.dm + ' 分钟', detail: gname(rShort.p.gameRefId) + ' · ' + ybFmtYmd(rShort.p.playDateYmd) });

  // 单日最多对局
  var dayCnt = {}, topDay = { ymd: '', n: 0 };
  for (i = 0; i < plays.length; i++) {
    var dymd = String(plays[i].playDateYmd || '');
    dayCnt[dymd] = (dayCnt[dymd] || 0) + 1;
    if (dayCnt[dymd] > topDay.n) topDay = { ymd: dymd, n: dayCnt[dymd] };
  }
  if (topDay.n) recs.push({ label: '单日最多对局', value: topDay.n + ' 场', detail: ybFmtYmd(topDay.ymd) });

  // 单桌最多人数
  var topTable = null;
  for (i = 0; i < plays.length; i++) {
    var tn = (plays[i].playerScores || []).length;
    if (!topTable || tn > topTable.n) topTable = { n: tn, p: plays[i] };
  }
  if (topTable) recs.push({ label: '单桌最多人数', value: topTable.n + ' 人', detail: gname(topTable.p.gameRefId) + ' · ' + ybFmtYmd(topTable.p.playDateYmd) });

  // 最长连胜：按所选年份对局时间顺序，看成员自身连续出场获胜
  var ordered = plays.slice().sort(function (a, b) {
    return String(a.playDate || a.playDateYmd || '').localeCompare(String(b.playDate || b.playDateYmd || ''));
  });
  var curS = {}, bestS = { n: 0, pid: null };
  for (i = 0; i < ordered.length; i++) {
    var osc = ordered[i].playerScores || [];
    for (j = 0; j < osc.length; j++) {
      var opid = osc[j].playerRefId;
      if (!memberIds[opid]) continue;
      if (osc[j].winner) {
        curS[opid] = (curS[opid] || 0) + 1;
        if (curS[opid] > bestS.n) bestS = { n: curS[opid], pid: opid };
      } else {
        curS[opid] = 0;                              // 输一场即断
      }
    }
  }
  if (bestS.n) recs.push({ label: '最长连胜', value: bestS.n + ' 连胜', detail: pname(bestS.pid) });

  // 最佳搭子（成员两两同场最多）
  var bestPair = { n: 0, a: null, b: null };
  for (var pbk in pairCnt) {
    if (pairCnt[pbk] > bestPair.n) {
      var pbb = pbk.split(':');
      bestPair = { n: pairCnt[pbk], a: Number(pbb[0]), b: Number(pbb[1]) };
    }
  }
  if (bestPair.n) recs.push({ label: '最佳搭子', value: bestPair.n + ' 场', detail: pname(bestPair.a) + ' × ' + pname(bestPair.b) });

  // 年度胜率王：成员、所选年份 ≥10 场，整数胜率（与站点口径一致）
  var wrBest = null;
  for (i = 0; i < activeIds.length; i++) {
    var wpid = activeIds[i];
    if (mPlays[wpid] < 10) continue;
    var wInt = Math.round((mWins[wpid] || 0) / mPlays[wpid] * 100);
    if (!wrBest || wInt > wrBest.rate || (wInt === wrBest.rate && (mWins[wpid] || 0) > wrBest.wins)) {
      wrBest = { pid: wpid, rate: wInt, wins: mWins[wpid] || 0, plays: mPlays[wpid] };
    }
  }
  if (wrBest) recs.push({ label: '年度胜率王', value: wrBest.rate + '%', detail: pname(wrBest.pid) + ' · ' + wrBest.wins + '胜/' + wrBest.plays + '场' });

  var recordsEl = document.getElementById('ybRecords');
  if (recordsEl) {
    var rHtml = '';
    for (i = 0; i < recs.length; i++) {
      rHtml += '<div class="yb-record">' +
        '<span class="yb-record-label">' + escapeHtml(recs[i].label) + '</span>' +   // 纪录名
        '<span class="yb-record-value">' + escapeHtml(recs[i].value) + '</span>' +   // 数值
        '<span class="yb-record-detail">' + escapeHtml(recs[i].detail) + '</span>' + // 归属
        '</div>';
    }
    recordsEl.innerHTML = rHtml || '<div class="yb-record"><span class="yb-record-detail">今年暂无数据</span></div>';
  }

  // ========== 5) 成员年度卡片（仅所选年份有出场者）==========
  var membersEl = document.getElementById('ybMembers');
  if (membersEl) {
    var cHtml = '';
    for (i = 0; i < activeIds.length; i++) {
      var pid2 = activeIds[i];
      var pl = pById[pid2];
      if (!pl) continue;                             // 理论上已由 memberIds 保证，防御一行
      var myP = mPlays[pid2] || 0;
      var myW = mWins[pid2] || 0;
      var myRate = myP ? Math.round(myW / myP * 100) : 0;

      // 年度最擅长：≥3 场且 ≥1 胜，整数胜率最高，同率比胜场（与站点 bestRateGames 同口径）
      var pgm = pg[pid2] || {};
      var best = null, most = null;
      for (var gk in pgm) {
        var gv = pgm[gk];
        // 最常玩：场次最多（并列取 gid 小者）
        if (!most || gv.plays > most.plays || (gv.plays === most.plays && Number(gk) < most.gid)) {
          most = { gid: Number(gk), plays: gv.plays };
        }
        if (gv.plays < 3 || gv.wins <= 0) continue;
        var gRate = Math.round(gv.wins / gv.plays * 100);
        if (!best || gRate > best.rate || (gRate === best.rate && gv.wins > best.wins)) {
          best = { gid: Number(gk), rate: gRate, wins: gv.wins, plays: gv.plays };
        }
      }

      // 新尝试款数：该成员历史首次玩到这款游戏发生在所选年份
      var newCnt = 0, fpm2 = firstPlay[pid2] || {};
      for (var ngk in fpm2) {
        if (String(fpm2[ngk]).slice(0, 4) === year) newCnt++; // 该游戏首次出场落在所选年份才算「新尝试」
      }

      // 最佳搭子
      var mb = mateBest[pid2];
      var bestTxt = best
        ? escapeHtml(gname(best.gid)) + ' · ' + best.rate + '%（' + best.wins + '/' + best.plays + '）'
        : '—';
      var mostTxt = most
        ? escapeHtml(gname(most.gid)) + ' · ' + most.plays + ' 场'
        : '—';
      var mateTxt = mb
        ? escapeHtml(pname(mb.id)) + ' · ' + mb.n + ' 场'
        : '—';

      cHtml += '<a class="yb-member" href="member.html?id=' + pid2 + '">' +
        '<div class="yb-member-head">' +
          renderAvatar(pl, 'width:44px;height:44px;font-size:16px;') +   // 头像：压到 44px 适配卡片头部
          '<div class="yb-member-heading">' +
            '<div class="yb-member-name">' + escapeHtml(pl.name) + '</div>' +
            '<div class="yb-member-meta">' + myP + ' 场 · 胜率 ' + myRate + '%（' + myW + '胜）</div>' +
          '</div>' +
        '</div>' +
        '<div class="yb-member-lines">' +
          '<div class="yb-member-line"><span class="yb-member-k">🎯 年度最擅长</span><span class="yb-member-v">' + bestTxt + '</span></div>' +
          '<div class="yb-member-line"><span class="yb-member-k">📚 最常玩</span><span class="yb-member-v">' + mostTxt + '</span></div>' +
          '<div class="yb-member-line"><span class="yb-member-k">🌱 新尝试</span><span class="yb-member-v">' + newCnt + ' 款</span></div>' +
          '<div class="yb-member-line"><span class="yb-member-k">🤝 最佳搭子</span><span class="yb-member-v">' + mateTxt + '</span></div>' +
        '</div>' +
        '</a>';
    }
    membersEl.innerHTML = cHtml || '<div class="member-profile-error">今年暂无成员出场记录</div>';
  }
}
