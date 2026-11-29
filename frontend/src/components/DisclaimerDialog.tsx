import { useEffect, useState } from "react";
import { Dialog } from "./Dialog";
import { Icon } from "./Icon";

interface DisclaimerDialogProps {
  open: boolean;
  /**
   * 用户完成一次选择后回调：
   * - wechatRisk=true：确认了本机微信库读取风险，之后可用「微信目录」直读；
   * - wechatRisk=false：只使用文件导入，不记录直读风险同意。
   */
  onAccept: (opts: { wechatRisk: boolean }) => void;
}

/** 使用须知是阻断式合规确认，ESC / 点击遮罩都不应被当作「已同意」，一律忽略。 */
const ignoreClose = () => {};

export function DisclaimerDialog({ open, onAccept }: DisclaimerDialogProps) {
  const [riskChecked, setRiskChecked] = useState(false);

  // 每次重新打开都从「未勾选」开始，避免上一次的勾选被静默沿用。
  useEffect(() => {
    if (open) setRiskChecked(false);
  }, [open]);

  return (
    <Dialog open={open} titleId="disclaimer-title" onClose={ignoreClose}>
      <div className="dialog__head">
        <p className="dialog__no">Before you start · 使用须知</p>
        <h2 className="dialog__title" id="disclaimer-title">
          这是一台只属于你的档案柜
        </h2>
      </div>
      <div className="dialog__body">
        <p>开始之前，请确认三件事：</p>
        <ul className="dialog__list">
          <li>
            <Icon name="shield" size={18} />
            <div>
              <strong>只处理你合法取得的内容</strong>
              聊天记录与录音应来自你本人参与的对话；涉及他人的信息，请确保已获得对方同意。
            </div>
          </li>
          <li>
            <Icon name="lock" size={18} />
            <div>
              <strong>数据只留在本机</strong>
              档案存放在本机数据库中，不上传云端。导出与删除都需要你主动操作。
            </div>
          </li>
          <li>
            <Icon name="key" size={18} />
            <div>
              <strong>微信直读只作用于本机副本</strong>
              密钥仅用于打开数据库副本；程序正常结束时会清理临时文件；不联网，原库保持只读。
            </div>
          </li>
        </ul>

        {/* 直读风险是与通用须知相互独立的第二项同意，必须显式勾选 */}
        <label className="risk-ack" htmlFor="wechat-risk-ack">
          <input
            id="wechat-risk-ack"
            type="checkbox"
            checked={riskChecked}
            onChange={(event) => setRiskChecked(event.target.checked)}
          />
          <span>
            我已了解：读取本机微信数据库存在合规不确定性，后果由我承担。
          </span>
        </label>

        <p className="hint-card">
          本工具不用于代发消息、自动化营销或获取他人数据。若你不确定材料来源是否合规，请先不要导入。
        </p>
      </div>
      <div className="dialog__foot">
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() => onAccept({ wechatRisk: false })}
        >
          仅使用文件导入
        </button>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!riskChecked}
          onClick={() => onAccept({ wechatRisk: true })}
        >
          我已知晓，开始使用
        </button>
      </div>
    </Dialog>
  );
}