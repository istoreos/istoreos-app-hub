local base = assert(arg[1])
local commands, action, state = {}, "save", "running"
local recovery_pending = false
local http = {method = "GET", token = "wrong", code = 200, headers = {}, body = nil}
function http.getenv() return http.method end
function http.status(code) http.code = code end
function http.header(key, value) http.headers[key] = value end
function http.prepare_content() end
function http.write_json(body) http.body = body end
function http.formvalue(key) if key == "token" then return http.token end; return action end
package.loaded["luci.http"] = http
local dispatcher = {context = {}}
function dispatcher.test_post_security()
	if http.method ~= "POST" then http.code = 405; return false end
	if http.token ~= dispatcher.context.authtoken then http.code = 403; return false end
	return true
end
package.loaded["luci.dispatcher"] = dispatcher
local container = {Image = "sha256:verified", State = {Health = {Status = "healthy"}},
	Config = {Env = {"DO_NOT_EXPOSE=fixture"}, Labels = {
		["io.istoreos.octop.owner"] = "octop", ["io.istoreos.octop.profile"] = "lite",
		["io.istoreos.octop.version"] = "1.0.3b8", ["io.istoreos.octop.data"] = "/mnt/disk/data",
		["io.istoreos.octop.workspace"] = "/mnt/disk/workspace"}}}
package.loaded["nixio.fs"] = {
	access = function(path) if path == "/etc/octop/transaction/phase" then return recovery_pending end; return true end,
	readfile = function(path)
		if path == "/proc/mounts" then return "/dev/sda1 /mnt/disk ext4 rw 0 0\n" end
		return "policy"
	end
}
package.loaded["luci.jsonc"] = {parse = function(value)
	if value == "policy" then return {version = "1.0.3b8"} end
	if value == "container" then return {container} end
	if value == "wizard" then return {password = "fixture-password"} end
end}
local desired = {port = "19088", image_profile = "full", enabled = "1"}
package.loaded["luci.model.uci"] = {cursor = function() return {
	get = function(self, config, section, key) return desired[key] end
} end}
package.loaded["luci.util"] = {
	trim = function(s) return (s or ""):match("^%s*(.-)%s*$") end,
	exec = function(command)
		commands[#commands + 1] = command
		if command:find(" status ", 1, true) then return state end
		if command:find(" port ", 1, true) then return "18088" end
		if command:find("container inspect", 1, true) then return "container" end
		if command:find("wizard-password", 1, true) then return "wizard" end
		error("Unexpected command")
	end
}
local task_calls = 0
local option = {}
function option:value() end
local section = {}
function section:append() end
function section:tab() end
function section:taboption() return setmetatable({}, {__index = option}) end
package.loaded["luci.model.tasks"] = {
	status = function() return {running = false, exit_code = 9} end,
	docker_map = function()
		return {section = function() return section end,
			on_after_apply = function() task_calls = task_calls + 1 end}
	end
}
local model = dofile(base .. "/model/octop.lua")
package.loaded["luci.model.octop"] = model
for _, port in ipairs({"1024", "18088", "65535"}) do assert(model.validate_port(port) == port) end
for _, port in ipairs({"0", "80", "65536", "1234;id", "1.2", "-1", ""}) do assert(not model.validate_port(port)) end
assert(model.validate_path("/mnt/disk/Configs/Octop"))
for _, path in ipairs({"/mnt/disk", "/etc/data", "/mnt/disk/../data", "/mnt/disk/./data",
	"/mnt/disk/a/..", "/mnt/disk/data/", "/mnt/disk/a b", "/mnt/disk/a;id", "/mnt/disk//a"}) do
	assert(not model.validate_path(path), path)
end
local data, workspace = model.paths()
assert(data[1] == "/mnt/disk/Configs/Octop" and workspace[1] == "/mnt/disk/Public/Octop")
local facts = model.status()
assert(facts.ready and facts.actual.port == "18088" and facts.desired.port == "19088")
assert(facts.actual.image_profile == "lite" and facts.desired.image_profile == "full")
assert(not facts.actual.Env and facts.task.exit_code == 9)
assert(facts.actual.oom_killed == false)
assert(not facts.recovery_pending)
recovery_pending = true; assert(model.status().recovery_pending); recovery_pending = false
container.State.OOMKilled = true
assert(model.status().actual.oom_killed == true)
container.State.OOMKilled = false
for _, command in ipairs(commands) do assert(not command:find("wizard-password", 1, true)) end
state = "exited"; assert(not model.status().ready)
state = "uninstalled"; assert(not model.status().actual)
state = ""; assert(model.status().state == "unavailable")
state = "running"

_G.translate = function(value) return value end
_G.Template = function(value) return value end
_G.luci = {http = http}
local map = dofile(base .. "/model/cbi/octop.lua")
map:on_after_apply(); assert(task_calls == 0 and map.message)
action = "upgrade"; map:on_after_apply(); assert(task_calls == 1)

dofile(base .. "/controller/octop.lua")
local controller = package.loaded["luci.controller.octop"]
local function reset(method, user, token)
	http.method, http.token, http.code, http.body = method, token, 200, nil
	dispatcher.context = {authsession = user and "fixture-session", authuser = user, authtoken = "correct"}
	commands = {}
end
reset("POST", nil, "correct"); controller.wizard_password(); assert(http.code == 403 and #commands == 0)
reset("POST", "guest", "correct"); controller.wizard_password(); assert(http.code == 403 and #commands == 0)
reset("GET", "root", "correct"); controller.wizard_password(); assert(http.code == 405 and #commands == 0)
reset("POST", "root", "wrong"); controller.wizard_password(); assert(http.code == 403 and #commands == 0)
reset("POST", "root", "correct"); controller.wizard_password()
assert(http.code == 200 and http.body.password == "fixture-password")
assert(http.headers["Cache-Control"] == "no-store, private")
reset("GET", nil); controller.status(); assert(http.code == 403 and #commands == 0)
reset("POST", "root"); controller.status(); assert(http.code == 405 and #commands == 0)
reset("GET", "root"); controller.status(); assert(http.code == 200 and http.body.ready)
for _, command in ipairs(commands) do assert(not command:find("wizard-password", 1, true)) end
print("PASS LuCI validators actual-vs-desired readonly-state save-vs-apply session method csrf no-cache")
