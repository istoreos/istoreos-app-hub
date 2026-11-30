module("luci.controller.octop", package.seeall)

function index()
	if not require("nixio.fs").access("/etc/config/octop") then return end
	local page = entry({"admin", "services", "octop"}, cbi("octop"), _("Octop"), 102)
	page.dependent = true
	page.sysauth = "root"
	page.sysauth_authenticator = "htmlauth"
	for _, action in ipairs({"status", "wizard_password"}) do
		local endpoint = entry({"admin", "services", "octop", action}, call(action))
		endpoint.leaf = true
		endpoint.sysauth = "root"
		endpoint.sysauth_authenticator = "htmlauth"
	end
end

local function authenticated()
	local context = require("luci.dispatcher").context
	if context.authsession and context.authuser == "root" then return true end
	require("luci.http").status(403, "Forbidden")
	return false
end

local function no_cache()
	local http = require "luci.http"
	http.header("Cache-Control", "no-store, private")
	http.header("Pragma", "no-cache")
	http.header("Referrer-Policy", "no-referrer")
end

function status()
	local http = require "luci.http"
	no_cache()
	if not authenticated() then return end
	if http.getenv("REQUEST_METHOD") ~= "GET" then http.status(405); return end
	http.prepare_content("application/json")
	http.write_json(require("luci.model.octop").status())
end

function wizard_password()
	local http = require "luci.http"
	no_cache()
	if not authenticated() then return end
	if not require("luci.dispatcher").test_post_security() then return end
	local value = require("luci.model.octop").wizard_password()
	if not value then http.status(409, "Setup password unavailable"); return end
	http.prepare_content("application/json")
	http.write_json({password = value})
end
