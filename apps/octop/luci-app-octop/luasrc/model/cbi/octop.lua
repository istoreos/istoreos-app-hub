local model = require "luci.model.octop"
local m = require("luci.model.tasks").docker_map("octop", "octop",
	"/usr/libexec/istorec/octop.sh", translate("Octop"),
	translate("Manage the Octop container here. Accounts, models, Agents and channels are configured in Octop."))
m.template = "octop/docker"
local apply = m.on_after_apply
function m.on_after_apply(self)
	if luci.http.formvalue("cbi.apply") == "save" then
		self.message = translate("Settings saved. Install/Apply replaces the container; Start uses the existing deployment.")
		self.auto_show_task = false
	else apply(self) end
end

local status = m:section(SimpleSection, translate("Service status"))
status:append(Template("octop/status"))
local section = m:section(NamedSection, "main", "main", translate("Deployment settings"),
	translate("Save stores settings for the next apply or boot. Install and Restart enable the service. Apply preserves the selected boot state. Removing the container keeps all persistent data."))
section.addremove = false
section:tab("runtime", translate("Runtime"))
section:tab("storage", translate("Storage"))
section:tab("access", translate("Access"))

local enabled = section:taboption("runtime", Flag, "enabled", translate("Start at boot"))
enabled.rmempty = false
enabled.default = "0"
local profile = section:taboption("runtime", ListValue, "image_profile", translate("Runtime profile"))
profile.default = "lite"
profile.rmempty = false
profile:value("lite", translate("Lite — core workbench"))
profile:value("full", translate("Full — browser, desktop, OCR and local vectors"))
profile.description = translate("Lite is the default. Full includes extra runtimes; model weights require an explicit download. Switching profiles preserves the same data. Full to Lite disables unavailable capabilities.")

local port = section:taboption("access", Value, "port", translate("Web port"))
port.default = "18088"
port.rmempty = false
function port.validate(self, value)
	return model.validate_port(value), translate("Use a port between 1024 and 65535.")
end
port.description = translate("Octop uses HTTP on this port on all interfaces. Keep firewall access under your control. Open it in a new tab when managing this device over HTTPS.")

local data_paths, workspace_paths = model.paths()
for _, definition in ipairs({
	{"data_path", "Octop data directory", data_paths,
		"Stores accounts, settings, conversations, secrets and model caches. A dedicated directory is required. Uninstall keeps this data."},
	{"workspace_path", "Workspace directory", workspace_paths,
		"Mounted at /workspace. Select this path in Octop to use it. The Agent can modify files in this directory. Changing storage requires removing the container first; no data is automatically moved."}
}) do
	local option = section:taboption("storage", Value, definition[1], translate(definition[2]))
	option.rmempty = false
	option.description = translate(definition[4])
	for _, path in ipairs(definition[3]) do option:value(path, path) end
	option.default = definition[3][1] or ""
	function option.validate(self, value)
		return model.validate_path(value), translate("Select a dedicated directory on a mounted disk. Use letters, numbers, underscore, hyphen and dot only.")
	end
end
return m
