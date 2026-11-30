-- Use the installed shared resolver and real Octop manifest. Inject only the
-- unavailable entry worker, without interrupting other applications.
local json = require "luci.jsonc"
local actual_port = assert(arg[1])
local file = assert(io.open('/usr/share/octop/octop-plugin.json'))
local manifest = file:read('*a'); file:close()
for _, fixture in ipairs({
	{'192.168.30.7:443', '192.168.30.7'}, {'router.lan:443', 'router.lan'}, {'[::1]:443', '[::1]'}
}) do
	local dependencies = {
		registration_dirs = {'/fixture'},
		fs = {
			dir = function() local emitted = false; return function()
				if not emitted then emitted = true; return '40-octop.json' end
			end end,
			readfile = function(path)
				if path == '/fixture/40-octop.json' then return manifest end
				if path == '/fixture-state' then return '{"active":"stopped"}' end
				return ''
			end
		},
		json = json, sys = {call = function() return 1 end},
		http = {getenv = function() return fixture[1] end},
		read_uci = function(key) if key == 'octop.main.runtime_port' then return actual_port end end,
		uci = {get_list = function() return {} end,
			get = function(_, config, section, option)
				if config == 'linkease_app_entry' then return '/fixture-state' end
				if config == 'octop' and option == 'runtime_port' then return actual_port end
				if config == 'octop' and option == 'port' then return '19088' end
			end}
	}
	local value = require('luci.model.linkease.apps_openwrt').new(dependencies):resolve('octop')
	assert(value.available and value.mode == 'external')
	assert(value.url == 'http://' .. fixture[2] .. ':' .. actual_port .. '/')
end
print('PASS unavailable-entry fallback uses real manifest, actual runtime port, IPv4 hostname IPv6 root')
