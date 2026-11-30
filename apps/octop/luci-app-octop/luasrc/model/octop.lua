local M = {}
local fs = require "nixio.fs"
local json = require "luci.jsonc"
local util = require "luci.util"
local runtime = "/usr/libexec/istorec/octop.sh "

function M.validate_port(value)
	if type(value) ~= "string" or not value:match("^%d+$") then return nil end
	local number = tonumber(value)
	if not number or number < 1024 or number > 65535 then return nil end
	return tostring(number)
end

function M.validate_path(value)
	if type(value) ~= "string" or not value:match("^/mnt/[%w_.-]+/[%w_./-]+$")
		or value:find("//", 1, true) or value:sub(-1) == "/"
		or value:match("/%.%.?/") or value:match("/%.%.?$") then return nil end
	return value
end

function M.paths()
	local data, workspace = {}, {}
	for line in (fs.readfile("/proc/mounts") or ""):gmatch("[^\n]+") do
		local mount = line:match("^%S+%s+(/mnt/[%w_.-]+)%s+")
		if mount then
			data[#data + 1] = mount .. "/Configs/Octop"
			workspace[#workspace + 1] = mount .. "/Public/Octop"
		end
	end
	return data, workspace
end

function M.status()
	local cursor = require("luci.model.uci").cursor()
	local policy = json.parse(fs.readfile("/usr/share/octop/runtime-policy.json") or "") or {}
	local desired = {}
	for _, key in ipairs({"image_profile", "port", "data_path", "workspace_path", "enabled"}) do
		desired[key] = cursor:get("octop", "main", key) or ""
	end
	local state = util.trim(util.exec(runtime .. "status 2>/dev/null"))
	local result = {state = state ~= "" and state or "unavailable", desired = desired,
		target_version = policy.version, ready = false,
		recovery_pending = fs.access("/etc/octop/transaction/phase") and true or false,
		resources = {lite_disk_gib = 4, full_disk_gib = 8, lite_available_mib = 512,
			full_available_mib = 1024, memory_limit_mib = 1024}}
	if state ~= "" and state ~= "uninstalled" then
		local objects = json.parse(util.exec("docker container inspect octop 2>/dev/null") or "")
		local object = objects and objects[1]
		local labels = object and object.Config and object.Config.Labels or {}
		if labels["io.istoreos.octop.owner"] == "octop" then
			result.actual = {version = labels["io.istoreos.octop.version"],
				image_profile = labels["io.istoreos.octop.profile"], image = object.Image,
				data_path = labels["io.istoreos.octop.data"], workspace_path = labels["io.istoreos.octop.workspace"]}
			result.actual.port = util.trim(util.exec(runtime .. "port 2>/dev/null"))
			result.actual.oom_killed = object.State and object.State.OOMKilled == true or false
			result.health = object.State and object.State.Health and object.State.Health.Status or state
			result.ready = state == "running" and result.health == "healthy"
		else result.state = "unavailable" end
	end
	result.task = require("luci.model.tasks").status("octop")
	return result
end

function M.wizard_password()
	-- Ordinary status never reads the native password file.
	local result = json.parse(util.exec(runtime .. "wizard-password 2>/dev/null") or "")
	if type(result) == "table" and type(result.password) == "string"
		and #result.password > 0 and #result.password <= 200 then return result.password end
end

return M
