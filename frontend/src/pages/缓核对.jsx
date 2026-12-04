import React, { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api.js";

// 缓核对有两副面孔：
//  1) 带 ?节点号=（可带 &证号=环斥-…）：双环互斥闸四字段视图，
//     环斥号点进来直接看到 节点号/活环数/互斥有无/核对点 与点中证；
//  2) 无查询参数：底座主链缓核对（环-节甲），保留原「半截清缓」等操作。

function 节点核对({ 节点号, 证号 }) {
  const [sp, setSp] = useSearchParams();
  const [k, setK] = useState(null);
  const [错, set错] = useState("");
  const [刷中, set刷中] = useState(false);

  const 刷 = () => {
    set刷中(true);
    set错("");
    const q = new URLSearchParams({ 节点号 });
    if (证号) q.set("证号", 证号);
    api(`/api/缓核对?${q.toString()}`)
      .then(setK)
      .catch((e) => set错(e.message))
      .finally(() => set刷中(false));
  };
  useEffect(() => {
    刷();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [节点号, 证号]);

  const 切节点 = (n) => {
    const next = new URLSearchParams();
    next.set("节点号", n);
    setSp(next);
  };

  return (
    <div className="卡">
      <h2>
        缓核对 · 双环互斥四字段
        <span className="副题">
          <Link className="链号" to="/互斥闸">
            ← 回双环互斥闸现场台
          </Link>
        </span>
      </h2>

      <div className="行">
        {["节甲", "节乙"].map((n) => (
          <button key={n} className={n === 节点号 ? "" : "次"} onClick={() => 切节点(n)}>
            {n}核对
          </button>
        ))}
        <button className="珀" onClick={刷} disabled={刷中}>
          {刷中 ? "核对中…" : "再核一次"}
        </button>
      </div>

      {错 && <div className="错">{错}</div>}

      {k && (
        <>
          <ul className="徽 四字段">
            <li>
              <b>{k.节点号}</b>
              <span>节点号</span>
            </li>
            <li>
              <b className="大数">{k.活环数}</b>
              <span>活环数（缓环仓同源）</span>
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

          <div className={`况 ${k.核对点 === "通过" ? "绿" : "红"}`}>
            {k.核对点 === "通过" ? (
              <>
                <span className="码 码绿">核对通过</span>
                环斥证专账、缓环仓环斥键行、边节点占用位三方一致。
                {k.证号 && (
                  <>
                    {" "}
                    活证：
                    <Link
                      className="链号"
                      to={`/缓核对?节点号=${encodeURIComponent(k.节点号)}&证号=${encodeURIComponent(k.证号)}`}
                    >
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

          {证号 && (
            <div className="点中证卡">
              <h3>环斥号点进 · 点中证</h3>
              <div className="票纹">
                点中证号：<b>{k.点中证号 || 证号}</b>
              </div>
              {k.点中 ? (
                <table className="点中表">
                  <tbody>
                    {["证号", "节点号", "环号", "票号", "入口", "态", "建时", "闭时"].map((c) => (
                      <tr key={c}>
                        <th>{c}</th>
                        <td className="票纹">{String(k.点中[c] ?? "—")}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <div className="错">该环斥证不属于节点「{节点号}」或不存在，点中为空。</div>
              )}
              <div className="行" style={{ marginTop: 10 }}>
                <Link className="钮 次" to={`/互斥闸?节点号=${encodeURIComponent(节点号)}`}>
                  回互斥闸看专账表
                </Link>
                <a
                  className="钮 次"
                  href={`/api/互斥证/下载?节点号=${encodeURIComponent(节点号)}`}
                >
                  下载本节点互斥行 CSV
                </a>
              </div>
            </div>
          )}

          <div className="对账明细">
            <span>互斥证数：{k.互斥证数}</span>
            <span>缓环仓行数（全键）：{k.缓环仓行数}</span>
            <span>占用计数：{k.占用计数}（{k.占用对齐 ? "对齐" : "不符"}）</span>
            <span>半截残留：{k.半截残留 ? "是" : "否"}</span>
            {k.半截环号?.length > 0 && <span className="错">半截环号：{k.半截环号.join("、")}</span>}
            {k.孤儿环?.length > 0 && <span className="错">有环无证：{k.孤儿环.join("、")}</span>}
            {k.孤证?.length > 0 && <span className="错">有证无环：{k.孤证.join("、")}</span>}
          </div>
        </>
      )}
    </div>
  );
}

function 底座核对() {
  const [k, setK] = useState(null);
  const [错, set错] = useState("");
  const 刷 = () => api("/api/缓核对").then(setK).catch((e) => set错(e.message));
  useEffect(() => {
    刷();
  }, []);
  const 半截 = async () => {
    set错("");
    try {
      await api("/api/半截清缓", { method: "POST", body: "{}" });
      刷();
    } catch (e) {
      set错(e.message);
    }
  };
  return (
    <div className="卡">
      <h2>
        缓核对（主链 · 环-节甲）
        <span className="副题">
          <Link className="链号" to="/互斥闸">
            双环互斥四字段核对 →
          </Link>
        </span>
      </h2>
      <div className="行">
        <button className="珀" onClick={刷}>
          再核一次
        </button>
        <button className="次" onClick={半截}>
          半截清缓
        </button>
      </div>
      {错 && <div className="错">{错}</div>}
      {k && (
        <ul className="徽">
          <li>
            <b>{k.核对位}</b>
            <span>核对位</span>
          </li>
          <li>
            <b>{String(k.环占用对齐)}</b>
            <span>环占用对齐</span>
          </li>
          <li>
            <b>{String(k.水位未越尾)}</b>
            <span>水位未越尾</span>
          </li>
          <li>
            <b>{String(k.半截脏)}</b>
            <span>半截脏</span>
          </li>
          <li>
            <b>{k.云落行}</b>
            <span>云落行</span>
          </li>
        </ul>
      )}
    </div>
  );
}

export default function 缓核对() {
  const [sp] = useSearchParams();
  const 节点号 = sp.get("节点号");
  const 证号 = sp.get("证号");
  if (节点号) return <节点核对 节点号={节点号} 证号={证号} />;
  return <底座核对 />;
}
