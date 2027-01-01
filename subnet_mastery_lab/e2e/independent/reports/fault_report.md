# Independent troubleshooting report

14 of 14 fault types repaired through the browser across 10 scenarios.

| Level | Requirements unmet at start | Faults revealed after solving | Duration (s) | Result |
|---|---|---|---|---|
| beginner | 5 | missing_vlan | 8.7 | Pass |
| intermediate | 7 | missing_vlan, subnet_mask, disconnected | 12.3 | Pass |
| advanced | 13 | trunk_mode, access_vlan, missing_vlan, unexpected_root, wrong_gateway, not_allowed | 12.8 | Pass |
| advanced | 8 | missing_vlan, encapsulation, trunk_mode, subnet_mask | 8.6 | Pass |
| advanced | 10 | disconnected, missing_subinterface, subnet_mask, missing_vlan, access_vlan | 8.6 | Pass |
| advanced | 13 | wrong_gateway, port_cost, subnet_mask, svi_down, missing_vlan, access_vlan | 12.6 | Pass |
| advanced | 8 | wrong_gateway, disconnected, missing_vlan, access_vlan, subnet_mask | 8.6 | Pass |
| advanced | 8 | encapsulation, not_allowed, access_vlan, subnet_mask, native_mismatch | 8.2 | Pass |
| advanced | 7 | access_vlan, encapsulation, disconnected, missing_vlan, wrong_gateway | 8.7 | Pass |
| advanced | 11 | wrong_gateway, missing_vlan, routing_disabled, svi_down, subnet_mask | 12.6 | Pass |

Problems: none
