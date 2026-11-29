import { Dialog } from "./Dialog";
import { Icon } from "./Icon";

interface DisclaimerDialogProps {
  open: boolean;
  onClose: () => void;
}

export function DisclaimerDialog({ open, onClose }: DisclaimerDialogProps) {
  return (
    <Dialog open={open} titleId="disclaimer-title" onClose={onClose}>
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
              密钥只在内存中使用，用于打开数据库副本，不写入配置、不联网；原库保持只读。
            </div>
          </li>
        </ul>
        <p className="hint-card">
          本工具不用于代发消息、自动化营销或获取他人数据。若你不确定材料来源是否合规，请先不要导入。
        </p>
      </div>
      <div className="dialog__foot">
        <button type="button" className="btn btn-primary" onClick={onClose}>
          我已知晓，开始使用
        </button>
      </div>
    </Dialog>
  );
}