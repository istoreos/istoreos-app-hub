module("luci.controller.bestnav", package.seeall)

-- 与本机 luci-app-homebox 同构：菜单 + CBI 配置页 + JSON 状态端点。
-- 菜单路径须与 app-meta 的 META_LUCI_ENTRY 保持一致：
--   /cgi-bin/luci/admin/services/bestnav
--
-- 状态一律问 /usr/libexec/istorec/bestnav.sh，不在 Lua 里拼 docker 命令，
-- 保证 LuCI 页、iStore 列表页、init.d 看到的是同一份事实。

local CTL = "/usr/libexec/istorec/bestnav.sh"

function index()
	if not nixio.fs.access("/etc/init.d/bestnav") then
		return
	end

	local page = entry({"admin", "services", "bestnav"}, cbi("bestnav"), _("BestNav"), 60)
	page.dependent = true

	entry({"admin", "services", "bestnav_status"}, call("action_status")).leaf = true
end

-- 供页面 XHR.poll 轮询：Docker 是否可用、容器是否部署/运行、端口与数据目录
function action_status()
	local sys  = require "luci.sys"
	local uci  = require "luci.model.uci".cursor()

	local state = (sys.exec(CTL .. " status 2>/dev/null") or ""):gsub("%s+", "")

	luci.http.prepare_content("application/json")
	luci.http.write_json({
		docker   = (sys.call("command -v docker >/dev/null 2>&1") == 0),
		deployed = (state ~= ""),
		running  = (state == "running"),
		state    = state,
		port     = uci:get("bestnav", "main", "port") or "10788",
		data     = uci:get("bestnav", "main", "data_dir") or "/opt/bestnav"
	})
end
