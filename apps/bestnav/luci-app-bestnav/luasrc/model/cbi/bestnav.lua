local m, s, o, d

m = Map("bestnav", translate("BestNav"),
	translate("Self-hosted navigation dashboard running in Docker containers."))

-- 保存后后台重建容器：首次要拉镜像，可能几分钟，放后台避免 LuCI 请求超时。
-- 页面下方的状态框每 5 秒轮询一次，重建进度在那里看得到。
function m.on_after_commit(self)
	-- 关闭 Enable 时只停容器，不再重建；重新启用时按新配置部署。
	local enabled = self.uci:get("bestnav", "main", "enabled")
	local action = (enabled == "0") and "stop" or "install"
	luci.sys.call("/usr/libexec/istorec/bestnav.sh " .. action
		.. " >/tmp/bestnav-install.log 2>&1 &")
end

s = m:section(TypedSection, "main", translate("Settings"))
s.anonymous = true
s.addremove = false

o = s:option(Flag, "enabled", translate("Enable"),
	translate("Start the container on boot and keep it running."))
o.default = "1"
o.rmempty = false

o = s:option(Value, "port", translate("Web port"),
	translate("Host port mapped to the container's 3000. Default 10788."))
o.datatype = "port"
o.default = "10788"
o.rmempty = false

o = s:option(Value, "data_dir", translate("Data directory"),
	translate("Where navigation data lives. Must be on a mounted disk (e.g. /mnt/nvme/bestnav), never in flash."))
o.default = "/opt/bestnav"
o.rmempty = false

o = s:option(Value, "image_tag", translate("Image tag"),
	translate("BestNav image version to deploy, e.g. 2.6.0."))
o.default = "2.6.0"
o.rmempty = false

o = s:option(Value, "registry", translate("Image registry"),
	translate("Tencent Cloud registry by default; Docker Hub is used automatically if it fails."))
o.default = "ccr.ccs.tencentyun.com/bestnav"
o.rmempty = false
o:value("ccr.ccs.tencentyun.com/bestnav", "腾讯云 TCR（国内推荐）")
o:value("winchtester", "Docker Hub")
o:value("registry.bestu.top/bestnav", "自建 registry")

o = s:option(Value, "name", translate("Container name"),
	translate("Change only when running two instances side by side."))
o.default = "bestnav"
o.rmempty = false

d = s:option(DummyValue, "_status", translate("Runtime status"))
d.template = "bestnav_status"

return m
