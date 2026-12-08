Set-ItemProperty -Path "HKCU:\Software\Kingsoft\KVip\lenovo" -Name "vip_status" -Value 0 -Type DWord
Set-ItemProperty -Path "HKCU:\Software\KDesk" -Name "key_kdesk_purchased" -Value 0 -Type DWord
Write-Host "已恢复原始非VIP状态"
