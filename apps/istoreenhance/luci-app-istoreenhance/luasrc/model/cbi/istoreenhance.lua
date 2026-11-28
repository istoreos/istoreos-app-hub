local m, s

local istoreenhance_model = require "luci.model.istoreenhance"
local uci = require "luci.model.uci".cursor()

m = Map("istoreenhance", translate("KSpeeder"), translate("KSpeeder is a tool to fix network issues for iStore."))

m:section(SimpleSection).template  = "istoreenhance_status"

s=m:section(TypedSection, "istoreenhance", translate("Global settings"))
s.addremove=false
s.anonymous=true

s:option(Flag, "enabled", translate("Enable")).rmempty=false

o = s:option(Flag, "gateway_mode", translate("Gateway mode"))
o.rmempty = false
o.description = translate("Allow explicitly paired clients to use this router as a KSpeeder gateway. Clients remain local until configured with the gateway key; LAN DNS is unchanged.")

local gateway_key = s:option(DummyValue, "_gateway_key", translate("Gateway authentication key"))
gateway_key.template = "istoreenhance_gateway_key"
gateway_key.description = translate("Enable gateway mode and save/apply to generate a key. On each client run ks-cli gateway use gateway --address ROUTER_IP:PORT and enter this key. Copy it only through a trusted router management connection.")

s:option(Value, "adminport", translate("Admin Port")).rmempty=false

s:option(Value, "port", translate("Port")).rmempty=false

o = s:option(Value, "cache", translate("Cache Path").."<b>*</b>")
o.rmempty = false
o.datatype = "string"

local blocks = istoreenhance_model.blocks()
local home = istoreenhance_model.home()

local paths, default_path = istoreenhance_model.find_paths(blocks, home, "Configs")
for _, val in pairs(paths) do
  o:value(val, val)
end
o.default = default_path

local gateway_link = s:option(DummyValue, "_gateway_dns")
gateway_link.template = "istoreenhance_gateway_dns"
gateway_link.adminport = tonumber(uci:get_first("istoreenhance", "istoreenhance", "adminport")) or 5003

return m


