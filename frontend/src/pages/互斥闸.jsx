import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api.js";

// 双环互斥闸（edgebuf 03）前端现场台。
// 铁律：页上所有活环数/互斥态都取服务端回包，页面不做任何本地加减；
// 建环、对撞、清台、清残全部走后端同一套事务闸，败方展示固定文案。

const 节点表 = ["节甲", "节乙"];
const 证列 = ["证号", "节点号", "环号", "票号", "入口", "态", "建时", "闭时"];

const enc = (s) => encodeURIComponent(s);
const 新票号 = (路) =>
  `web-${路}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;

function 灯点({ 点, 灯 }) {
  const 红 = 点 === "红" || 灯 === "红";
  return (
    <span className={`灯 ${红 ? "红" : "绿"}`}>
      <i />
      {红 ? "红" : "绿"}
    </span>
  );
}

function 四字段({ k }) {
  if (!k) return null;
  return (
    <ul className="徽 四字段">
      <li>
        <b>{k.节点号}</b>
        <span>节点号</span>
      </li>
      <li>
        <b className="大数">{k.活环数}</b>
        <span>活环数</span>
      </li>
      <li>
        <b>{k.互斥有无}</b>
        <span>互斥有无</span>
      </li>
      <li>
        <b>
          <span className={`灯 ${k.核对点 === "通过" ? "绿" : "红"}`}>
            <i />
            {k.核对点}
          </span>
        </b>
        <span>核对点</span>
      </li>
    </ul>
  );
}

function 对撞道({ r, 节点 }) {
  const 胜 = r.胜 === true;
  return (
    <div className={`道 ${胜 ? "胜" : "败"}`}>
      <div className="道头">
        <strong>{r.路}</strong>
        <span className={`章 ${胜 ? "章绿" : "章红"}`}>{胜 ? "胜" : "败"}</span>
      </div>
      <div className="票纹">票号：{r.票号}</div>
      {胜 ? (
        <>
          <div className="道行">
            环斥证：
            <Link className="链号" to={`/缓核对?节点号=${enc(节点)}&证号=${enc(r.证号)}`}>
              {r.证号}
            </Link>
          </div>
          <div className="票纹">环号：{r.环号}</div>
          {r.幂等 ? <div className="小签">同票幂等返回</div> : <div className="小签">新环斥证落账</div>}
        </>
      ) : (
        <>
          <div className="道行">
            <span className="码">{r.错码}</span>
            {r.活证号 && (
              <Link className="链号" to={`/缓核对?节点号=${enc(节点)}&证号=${enc(r.活证号)}`}>
                占闸活证 {r.活证号}
              </Link>
            )}
          </div>
          <div className="败文">{r.文案}</div>
        </>
      )}
    </div>
  );
}

export default function 互斥闸() {
  const [节, set节] = useState("节甲");
  const [k, setK] = useState(null);
  const [仓, set仓] = useState([]);
  const [边, set边] = useState([]);
  const [证, set证] = useState([]);
  const [情, set情] = useState(null);
  const [报告, set报告] = useState(null);
  const [回执, set回执] = useState(null);
  const [错, set错] = useState("");
  const [忙, set忙] = useState({});
  const 在忙 = useRef(false);

  const 刷 = useCallback(
    async (n = 节) => {
      const [k1, 仓1, 边1, 证1, 情1] = await Promise.all([
        api(`/api/缓核对?节点号=${enc(n)}`),
        api("/api/列表/缓环仓"),
        api("/api/列表/边节点"),
        api(`/api/互斥证?节点号=${enc(n)}`),
        api("/api/情览"),
      ]);
      setK(k1);
      set仓(Array.isArray(仓1) ? 仓1 : []);
      set边(Array.isArray(边1) ? 边1 : []);
      set证(Array.isArray(证1) ? 证1 : []);
      set情(情1);
    },
    [节]
  );

  useEffect(() => {
    刷().catch((e) => set错(e.message));
  }, [刷]);

  // 控制台灯号定时回源刷新；有动作在飞时跳过，避免抢读。
  useEffect(() => {
    const t = setInterval(() => {
      if (!在忙.current) 刷().catch(() => {});
    }, 5000);
    return () => clearInterval(t);
  }, [刷]);

  const 动作 = async (名, 路径, 体, 目标, 是对撞 = false) => {
    set忙((m) => ({ ...m, [名]: true }));
    set错("");
    set回执(null);
    在忙.current = true;
    try {
      const d = await api(路径, { method: "POST", body: JSON.stringify(体 ?? {}) });
      if (是对撞) set报告(d);
      set回执({ 名, 数据: d });
      if (目标) set节(目标);
      await 刷(目标 || 节);
    } catch (e) {
      set错(e.message);
    } finally {
      set忙((m) => ({ ...m, [名]: false }));
      在忙.current = false;
    }
  };

  const 建甲 = () =>
    动作("建甲", "/api/甲/建环", { 票号: 新票号("甲") }, "节甲");
  const 建乙 = () =>
    动作("建乙", "/api/乙/建环", { 票号: 新票号("乙") }, "节乙");
  const 对撞 = () =>
    动作("对撞", "/api/双环对撞", { 节点号: 节 }, 节, true);
  const 清台 = () => 动作("清台", "/api/互斥清台", { 节点号: 节 }, 节);
  const 栽残 = () => 动作("栽残", "/api/互斥闸/栽残", { 节点号: 节 }, 节);
  const 清残 = () => 动作("清残", "/api/互斥闸/拉起清残", { 节点号: 节 }, 节);

  // —— 三账同源对账：三个数字分别直接取自服务端三个账本，页面只展示不计算水位 ——
  const 仓环斥行数 = 仓.filter((r) => r.节点号 === 节 && r.建键 === "环斥").length;
  const 边节点行 = 边.find((r) => r.节点号 === 节) || {};
  const 占用计数 = 边节点行.活环数 ?? "—";
  const 三账齐 =
    k && k.活环数 === 仓环斥行数 && Number(占用计数) === k.活环数;

  const 回执数据 = 回执?.数据;
  const 回执败 = 回执数据 && 回执数据.ok === false;

  return (
    <div>
      <div className="卡">
        <h2>
          双环互斥闸
          <span className="副题">同一节点同一时刻只许一只活环 · 权威线：环斥证专账（部分唯一索引裁决）</span>
        </h2>

        <div className="行 节点切">
          <span className="标签">当前核对节点：</span>
          {节点表.map((n) => (
            <button
              key={n}
              className={节 === n ? "" : "次"}
              onClick={() => set节(n)}
              aria-pressed={节 === n}
            >
              {n}
            </button>
          ))}
          <span className="标签">（甲乙建环入口始终拆开，点按钮即落到对应节点）</span>
        </div>

        <div className="行">
          <button className="珀" onClick={建甲} disabled={忙.建甲}>
            {忙.建甲 ? "节甲建环中…" : "节甲建环 · /api/甲/建环"}
          </button>
          <button className="珀" onClick={建乙} disabled={忙.建乙}>
            {忙.建乙 ? "节乙建环中…" : "节乙建环 · /api/乙/建环"}
          </button>
          <button onClick={对撞} disabled={忙.对撞}>
            {忙.对撞 ? "双线程对撞中…" : `双环对撞（真双线程抢${节}）`}
          </button>
        </div>
        <div className="行">
          <button className="次" onClick={清台} disabled={忙.清台}>
            {忙.清台 ? "清台中…" : `互斥清台（${节}）`}
          </button>
          <button className="次" onClick={栽残} disabled={忙.栽残}>
            {忙.栽残 ? "栽种中…" : "栽半截残环（料袋现场）"}
          </button>
          <button className="次" onClick={清残} disabled={忙.清残}>
            {忙.清残 ? "拉起清残中…" : "拉起清残（清半截·回水位）"}
          </button>
          <button className="次" onClick={() => 刷(节).catch((e) => set错(e.message))}>
            刷新回源
          </button>
        </div>

        {错 && <div className="错">请求失败：{错}</div>}

        {回执 && !回执败 && 回执.名 === "建甲" && 回执数据.ok && (
          <div className="况 绿">
            <span className="码 码绿">建环成功</span>
            环斥证 <Link className="链号" to={`/缓核对?节点号=${enc(回执数据.节点号)}&证号=${enc(回执数据.证号)}`}>{回执数据.证号}</Link>
            ｜环号 {回执数据.环号}
            {回执数据.幂等 ? "｜同票幂等返回原证" : "｜新证落账，三账一次改齐"}
          </div>
        )}
        {回执 && !回执败 && 回执.名 === "建乙" && 回执数据.ok && (
          <div className="况 绿">
            <span className="码 码绿">建环成功</span>
            环斥证 <Link className="链号" to={`/缓核对?节点号=${enc(回执数据.节点号)}&证号=${enc(回执数据.证号)}`}>{回执数据.证号}</Link>
            ｜环号 {回执数据.环号}
            {回执数据.幂等 ? "｜同票幂等返回原证" : "｜节乙独立入口，票不串节甲"}
          </div>
        )}
        {回执败 && (
          <div className="况 红">
            <div>
              <span className="码">{回执数据.错码}</span>
              败方回包（HTTP 200 闭包，固定文案）
            </div>
            <div className="败文">{回执数据.文案}</div>
            {回执数据.活证号 && (
              <div className="票纹">
                占闸活证：
                <Link className="链号" to={`/缓核对?节点号=${enc(回执数据.节点号 || 节)}&证号=${enc(回执数据.活证号)}`}>
                  {回执数据.活证号}
                </Link>
              </div>
            )}
          </div>
        )}
        {回执 && 回执.名 === "清台" && 回执数据 && (
          <div className="况 绿">
            互斥场已清：节点 {回执数据.节点号}（环斥证/清残账/环斥与半截键环行已清，主链预置环保留），占用计数归零。
          </div>
        )}
        {回执 && 回执.名 === "栽残" && 回执数据 && (
          <div className="况 红">
            <span className="码">半截残环已栽</span>
            {回执数据.环号} —— 环行在、环斥证空、占用虚高；核对点：
            <灯点 点={回执数据.核对?.核对点} />
            （应立即转红，点「拉起清残」收口）
          </div>
        )}
        {回执 && 回执.名 === "清残" && 回执数据 && (
          <div className="况 绿">
            拉起清残完成：清掉 <b>{回执数据.清残数}</b> 枚半截残环并入环斥清残账；
            {回执数据.清残.map((q) => (
              <span key={q.残号} className="小签">
                {q.环号} → {q.残号}
              </span>
            ))}
            活环数已按缓环仓重算回建前水位，未给残环补证（禁假双真）。
          </div>
        )}
      </div>

      {报告 && (
        <div className="卡">
          <h2>
            对撞现场报告
            <span className="副题">
              {报告.并发模型} ｜节点 {报告.节点号} ｜ 清场后两路 Barrier 对齐并发
            </span>
          </h2>
          <div className="车道">
            {报告.线程结果.map((r) => (
              <对撞道 key={r.路} r={r} 节点={报告.节点号} />
            ))}
          </div>
          {报告.败方 && (
            <div className="况 红">
              <span className="码">{报告.败方.错码}</span>
              败方固定文案：{报告.败方.文案}
            </div>
          )}
          <div className="行" style={{ marginTop: 12 }}>
            <Link className="钮 次" to={`/缓核对?节点号=${enc(报告.节点号)}`}>
              环斥号点进缓核对四字段
            </Link>
            <Link className="钮 次" to={`/缓环仓`}>
              去缓环仓看同源行数
            </Link>
            <button className="次" onClick={() => set报告(null)}>
              收起报告
            </button>
          </div>
        </div>
      )}

      <div className="卡">
        <h2>
          缓核对 · 四字段
          <span className="副题">节点号 / 活环数 / 互斥有无 / 核对点（同轮刷新边节点册与缓环仓）</span>
        </h2>
        <四字段 k={k} />
        {k && (
          <>
            <div className={`况 ${k.核对点 === "通过" ? "绿" : "红"}`}>
              {k.核对点 === "通过" ? (
                <>
                  <span className="码 码绿">核对通过</span>
                  证账、缓环仓环斥键行、边节点占用位三方一次改齐。
                  {k.证号 && (
                    <>
                      {" "}当前活证：
                      <Link className="链号" to={`/缓核对?节点号=${enc(k.节点号)}&证号=${enc(k.证号)}`}>
                        {k.证号}
                      </Link>
                    </>
                  )}
                </>
              ) : (
                <>
                  <span className="码">{k.错码 || "双环互斥"}</span>
                  核对转红，红因：
                  {k.红因?.map((y) => (
                    <span key={y} className="红因签">
                      {y}
                    </span>
                  ))}
                </>
              )}
            </div>

            <div className="三账">
              <div className="账">
                <b>{k.活环数}</b>
                <span>缓核对·活环数（服务端）</span>
              </div>
              <div className="账">
                <b>{仓环斥行数}</b>
                <span>缓环仓·建键=环斥 行数（同源）</span>
              </div>
              <div className="账">
                <b>{占用计数}</b>
                <span>边节点册·活环数占用位</span>
              </div>
            </div>
            <div className={`对齐 ${三账齐 ? "对齐ok" : "对齐bad"}`}>
              {三账齐
                ? "✓ 三账同源对齐：页面只取数，未做本地加减"
                : "✗ 三账不一致：当场转红，请点「刷新回源」或「拉起清残」"}
              {情 && <span className="旁听">｜溢弃账旁听一行：溢弃行 {情.溢弃行}（不进本闸料词）</span>}
            </div>
            {k.半截残留 && (
              <div className="票纹" style={{ marginTop: 6 }}>
                半截残留环号：{k.半截环号?.join("、")}
              </div>
            )}
          </>
        )}
      </div>

      <div className="卡">
        <h2>
          环斥证专账
          <span className="副题">
            按节点号过滤（当前：{节}），默认节点号倒序；证号前缀「环斥」，点证号进缓核对四字段
          </span>
        </h2>
        <div className="行">
          <a className="钮 珀" href={`/api/互斥证/下载?节点号=${enc(节)}`}>
            下载「{节}」互斥行 CSV
          </a>
          <a className="钮 次" href="/api/互斥证/下载">
            下载全部互斥行 CSV（节点号倒序）
          </a>
        </div>
        <div className="表滚">
          <table>
            <thead>
              <tr>
                {证列.map((c) => (
                  <th key={c}>{c}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {证.length === 0 && (
                <tr>
                  <td colSpan={证列.length} className="空行">
                    「{节}」暂无环斥证（互斥流水翻空）——点上方建环或对撞立证。
                  </td>
                </tr>
              )}
              {证.map((r) => (
                <tr key={r.证号}>
                  <td>
                    <Link
                      className="链号"
                      to={`/缓核对?节点号=${enc(r.节点号)}&证号=${enc(r.证号)}`}
                    >
                      {r.证号}
                    </Link>
                  </td>
                  <td>{r.节点号}</td>
                  <td className="票纹">{r.环号}</td>
                  <td className="票纹">{r.票号}</td>
                  <td className="票纹">{r.入口}</td>
                  <td>
                    <span className={r.态 === "活" ? "态活" : "态闭"}>{r.态}</span>
                  </td>
                  <td className="票纹">{r.建时}</td>
                  <td className="票纹">{r.闭时 || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
