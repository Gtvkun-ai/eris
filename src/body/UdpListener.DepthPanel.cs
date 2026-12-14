using Godot;
using System;
using System.Text.Json;

public partial class UdpListener : Node2D
{
	// DepthPanel UI đã retire; chỉ giữ lại bước capture & persist snapshot
	// identity_runtime cho cognition và đồng bộ maintenance.
	private void TryCaptureIdentityRuntimeBlock(string raw)
	{
		if (string.IsNullOrWhiteSpace(raw))
			return;
		try
		{
			using JsonDocument doc = JsonDocument.Parse(raw);
			JsonElement root = doc.RootElement;
			JsonElement block;
			if (root.ValueKind == JsonValueKind.Object
				&& root.TryGetProperty("identity_runtime", out block)
				&& block.ValueKind == JsonValueKind.Object)
			{
				_latestIdentityRuntimeJson = block.GetRawText();
			}
			else if (root.ValueKind == JsonValueKind.Object
				&& root.TryGetProperty("depth_v2", out block)
				&& block.ValueKind == JsonValueKind.Object)
			{
				_latestIdentityRuntimeJson = block.GetRawText();
			}
			else
			{
				return;
			}
			SaveIdentityRuntimeState();
		}
		catch (Exception ex)
		{
			GD.PrintErr($"[IdentityPanel] capture failed: {ex.Message}");
		}
	}

	private void SaveIdentityRuntimeState()
	{
		if (string.IsNullOrWhiteSpace(_latestIdentityRuntimeJson))
			return;
		try
		{
			using var file = Godot.FileAccess.Open(IdentityRuntimeStatePath, Godot.FileAccess.ModeFlags.Write);
			file?.StoreString(_latestIdentityRuntimeJson);
		}
		catch (Exception ex)
		{
			GD.PrintErr($"[IdentityPanel] save failed: {ex.Message}");
		}
	}
}
