#nullable enable
using Godot;
using System;
using System.Collections.Generic;
using System.IO;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;

namespace ErisStudio;

/// <summary>
/// Eris 3D Philosophy Studio v2 (Godot 4 GL Compatibility, 100% Procedural Shaders + 3D FX).
/// Features:
/// - Custom GLSL Shaders: Dark Mirror Rain-Ripple Floor, Procedural Nebula Eclipse Sky,
///   and Full-Screen Post-Process (Vignette, Film Grain, Chromatic Aberration & Glitch).
/// - 3 Distinct 3D Visual Metaphors across beats:
///   1) Rainy Mirror Abyss & Moonlight Beams
///   2) 84-Shard Crystal Boundary Wall -> Bullet-Time Slow-Motion 3D Shatter
///   3) Giant 5-Ring Celestial Astrolabe + Time-Stop Void (yan_warning)
/// - Drop-in AI 3D Model (.glb/.gltf) auto-loader from src/studio/props/
/// - Live UDP Expression/Motion Director -> Eris Live2D (127.0.0.1:4252)
/// </summary>
public partial class Studio3DDirector : Node3D
{
	private sealed record StoryBeat(
		string Id,
		float DurationSec,
		string Emotion,
		string Motion,
		Vector3 CamPos,
		Vector3 CamLookAt,
		float CamFov,
		Color PrimaryColor,
		Color AccentColor,
		Color FogColor,
		float GlitchBurst,
		float AmbientGlitch,
		int WorldMode, // 0=RainAbyss, 1=WallTension, 2=SlowMoShatter, 3=AstrolabeTimeStop, 4=OutroCalm
		string BoardTag,
		string BoardTitle,
		string[] BoardLines,
		string Subtitle
	);

	private sealed class ShatterShard
	{
		public MeshInstance3D Node = null!;
		public Vector3 RestPos;
		public Vector3 Velocity;
		public Vector3 AngularVel;
		public Vector3 OrbitAxis;
		public float OrbitRadius;
		public float Phase;
	}

	// --- Core 3D Nodes ---
	private Camera3D _camera = null!;
	private Godot.Environment _env = null!;
	private SpotLight3D _keySpot = null!;
	private OmniLight3D _rimLight = null!;
	private OmniLight3D _coreLight = null!;

	// --- Shader Materials ---
	private ShaderMaterial _floorShaderMat = null!;
	private ShaderMaterial _skyShaderMat = null!;
	private ShaderMaterial _postShaderMat = null!;

	// --- World A: Rain, Gothic Archway & Tipped Scales of Justice ---
	private CpuParticles3D _rainParticles = null!;
	private CpuParticles3D _emberParticles = null!;
	private Node3D _lightPillarsRoot = null!;
	private Node3D _scalesRoot = null!;
	private Node3D _scalesBeam = null!;

	// --- World B: 84-Shard Shattering Boundary Wall ---
	private Node3D _wallRoot = null!;
	private readonly List<ShatterShard> _shards = new();
	private StandardMaterial3D _shardMat = null!;
	private float _shatterClock;
	private bool _shatterActive;

	// --- World C: 5-Ring Celestial Astrolabe ---
	private Node3D _astrolabeRoot = null!;
	private readonly List<Node3D> _astrolabeRings = new();
	private StandardMaterial3D _astrolabeGoldMat = null!;
	private StandardMaterial3D _astrolabeCoreMat = null!;

	// --- Drop-in AI .glb Prop ---
	private Node3D? _customPropRoot;
	private string _loadedPropName = "(none - drop .glb in src/studio/props/)";

	// --- Screen-Left Glassmorphic Teaching Board (with dark glitch/spark FX!) ---
	private PanelContainer? _holoPanel2D;
	private StyleBoxFlat _holoStyle = null!;
	private ColorRect _holoGlitchOverlay = null!;
	private ShaderMaterial _holoGlitchMat = null!;
	private Label _holoTagLabel = null!;
	private Label _holoTitleLabel = null!;
	private RichTextLabel _holoBodyLabel = null!;
	private ColorRect _holoAccentBar = null!;
	private string _holoCleanTitle = "";
	private float _holoPopAnim = 1.0f;
	private readonly Random _glitchRng = new(1337);

	// --- HUD / Post-Process Layer ---
	private CanvasLayer _postLayer = null!;
	private CanvasLayer _hudLayer = null!;
	private Control _hudPanel = null!;
	private Label _hudStatusLabel = null!;
	private PanelContainer _subtitlePanel = null!;
	private Label _subtitleLabel = null!;
	private Control _erisGuideOverlay = null!;
	private Control _verticalMaskOverlay = null!;

	// --- Director State ---
	private StoryBeat[] _beats = Array.Empty<StoryBeat>();
	private int _beatIndex;
	private float _beatElapsed;
	private float _time;
	private bool _autoPlay = true;
	private bool _showHud = true;
	private bool _showSubtitle = true;
	private bool _showErisGuide = false;
	private bool _verticalMask = false;
	private bool _renderMode = false;
	private bool _renderFinished = false;

	private Vector3 _camCurrentPos = new(0.9f, 2.2f, 6.4f);
	private Vector3 _camCurrentLook = new(-0.8f, 1.5f, -0.4f);
	private Vector3 _camTargetPos = new(0.9f, 2.2f, 6.4f);
	private Vector3 _camTargetLook = new(-0.8f, 1.5f, -0.4f);
	private float _camCurrentFov = 46.0f;
	private float _camTargetFov = 46.0f;

	private Color _curPrimary = new(0.28f, 0.52f, 0.96f);
	private Color _curAccent = new(0.95f, 0.72f, 0.32f);
	private Color _curFog = new(0.02f, 0.025f, 0.05f);
	private Color _tgtPrimary = new(0.28f, 0.52f, 0.96f);
	private Color _tgtAccent = new(0.95f, 0.72f, 0.32f);
	private Color _tgtFog = new(0.02f, 0.025f, 0.05f);
	private float _glitchLevel;
	private float _ambientGlitch;

	// --- Live2D UDP Bridge ---
	private UdpClient? _udp;
	private int _udpSeq;
	private const string Live2DHost = "127.0.0.1";
	private const int Live2DPort = 4252;

	public override void _Ready()
	{
		GetViewport().TransparentBg = false;
		DisplayServer.WindowSetFlag(DisplayServer.WindowFlags.Transparent, false);
		DisplayServer.WindowSetFlag(DisplayServer.WindowFlags.Borderless, false);
		DisplayServer.WindowSetTitle("Eris 3D Philosophy Studio v2 — Shader & Procedural FX");
		DisplayServer.WindowSetSize(new Vector2I(1600, 900));

		InitUdpBridge();
		BuildEnvironmentAndLights();
		BuildProceduralNebulaSky();
		BuildMirrorRippleFloor();
		BuildRainAndLightPillars();
		BuildShatteringBoundaryWall();
		BuildCelestialAstrolabe();
		TryLoadDropInGlbProp();
		BuildHologramBoard3D();
		BuildCamera();
		BuildPostProcessAndHud();
		BuildTimeline();
		TryLoadRenderManifest();

		ApplyBeat(0, sendUdp: true);
		GD.Print("[Studio3D v2] Ready. Keys: Space=Play/Pause, 1-5=Worlds, B=Manual Shatter, H=HUD, S=Sub, G=Eris Guide, V=9:16.");
	}

	public override void _ExitTree()
	{
		try { _udp?.Close(); } catch { }
		_udp = null;
	}

	public override void _UnhandledInput(InputEvent @event)
	{
		if (@event is not InputEventKey key || !key.Pressed || key.Echo)
			return;

		switch (key.Keycode)
		{
			case Key.Space:
				_autoPlay = !_autoPlay;
				UpdateHudStatus();
				break;
			case Key.Key1: _autoPlay = false; ApplyBeat(0, true); break;
			case Key.Key2: _autoPlay = false; ApplyBeat(1, true); break;
			case Key.Key3: _autoPlay = false; ApplyBeat(2, true); break;
			case Key.Key4: _autoPlay = false; ApplyBeat(3, true); break;
			case Key.Key5: _autoPlay = false; ApplyBeat(4, true); break;
			case Key.Right: ApplyBeat((_beatIndex + 1) % _beats.Length, true); break;
			case Key.Left: ApplyBeat((_beatIndex - 1 + _beats.Length) % _beats.Length, true); break;
			case Key.B:
				// Manual slow-mo shatter trigger
				_shatterActive = true;
				_shatterClock = 0.0f;
				_glitchLevel = 0.85f;
				break;
			case Key.H:
				_showHud = !_showHud;
				_hudPanel.Visible = _showHud;
				break;
			case Key.S:
				_showSubtitle = !_showSubtitle;
				_subtitlePanel.Visible = _showSubtitle;
				break;
			case Key.G:
				_showErisGuide = !_showErisGuide;
				_erisGuideOverlay.Visible = _showErisGuide;
				break;
			case Key.V:
				_verticalMask = !_verticalMask;
				_verticalMaskOverlay.Visible = _verticalMask;
				break;
			case Key.R:
				_autoPlay = true;
				ApplyBeat(0, true);
				break;
		}
	}

	public override void _Process(double delta)
	{
		float dt = (float)delta;
		_time += dt;

		if (_autoPlay && _beats.Length > 0 && !_renderFinished)
		{
			_beatElapsed += dt;
			if (_beatElapsed >= _beats[_beatIndex].DurationSec)
			{
				if (_renderMode && _beatIndex + 1 >= _beats.Length)
				{
					_renderFinished = true;
					GD.Print("[Studio3D v2] Render manifest finished. Quitting cleanly.");
					GetTree().Quit();
					return;
				}
				ApplyBeat((_beatIndex + 1) % _beats.Length, sendUdp: true);
			}
		}

		int mode = _beats.Length > 0 ? _beats[_beatIndex].WorldMode : 0;

		// 1. Smooth Camera Choreography + subtle cinematic drift
		float camLerp = 1.0f - Mathf.Exp(-2.3f * dt);
		_camCurrentPos = _camCurrentPos.Lerp(_camTargetPos, camLerp);
		_camCurrentLook = _camCurrentLook.Lerp(_camTargetLook, camLerp);
		_camCurrentFov = Mathf.Lerp(_camCurrentFov, _camTargetFov, camLerp);
		_camera.Fov = _camCurrentFov;

		float shakeMag = _glitchLevel * 0.09f;
		Vector3 sway = new(
			Mathf.Sin(_time * 0.52f) * 0.10f + Mathf.Sin(_time * 37.0f) * shakeMag,
			Mathf.Cos(_time * 0.41f) * 0.06f + Mathf.Cos(_time * 43.0f) * shakeMag,
			Mathf.Sin(_time * 0.29f) * 0.05f
		);
		_camera.GlobalPosition = _camCurrentPos + sway;
		_camera.LookAt(_camCurrentLook, Vector3.Up);

		// 2. Smooth Mood Palette & Shaders
		float colLerp = 1.0f - Mathf.Exp(-2.6f * dt);
		_curPrimary = _curPrimary.Lerp(_tgtPrimary, colLerp);
		_curAccent = _curAccent.Lerp(_tgtAccent, colLerp);
		_curFog = _curFog.Lerp(_tgtFog, colLerp);

		_keySpot.LightColor = _curPrimary.Lightened(0.25f);
		_rimLight.LightColor = _curAccent;
		_coreLight.LightColor = _curAccent;
		_env.FogLightColor = _curFog;
		_env.BackgroundColor = _curFog * 0.35f;

		_floorShaderMat.SetShaderParameter("u_time", _time);
		_floorShaderMat.SetShaderParameter("u_grid_color", _curAccent);
		_floorShaderMat.SetShaderParameter("u_ripple_intensity", mode == 0 || mode == 4 ? 1.0f : 0.35f);

		_skyShaderMat.SetShaderParameter("u_time", _time);
		_skyShaderMat.SetShaderParameter("u_primary_color", _curPrimary);
		_skyShaderMat.SetShaderParameter("u_accent_color", _curAccent);

		// Decay burst glitch down to ambient glitch
		_glitchLevel = Mathf.Lerp(_glitchLevel, _ambientGlitch, 1.0f - Mathf.Exp(-4.5f * dt));
		_postShaderMat.SetShaderParameter("u_time", _time);
		_postShaderMat.SetShaderParameter("u_glitch", _glitchLevel);
		_postShaderMat.SetShaderParameter("u_vignette", mode == 3 ? 0.85f : 0.52f);

		// 3. Animate World A (Rain + Pillars), World B (84-Shard Shatter), World C (Astrolabe)
		UpdateWorlds(dt, mode);

		// 4. Screen-Left Teaching Board + Creepy Glitch/Twitch FX during Dark/Yan beats!
		_holoPopAnim = Mathf.Lerp(_holoPopAnim, 1.0f, 1.0f - Mathf.Exp(-6.0f * dt));
		if (_holoPanel2D != null)
		{
			bool darkGlitch = (mode == 3);
			bool shatterJolt = (mode == 2 && _beatElapsed < 1.2f);
			float boardGlitch = darkGlitch ? 0.85f : (shatterJolt ? 0.55f : 0.0f);

			float gx = 0.0f;
			float gy = 0.0f;
			float alpha = _holoPopAnim;

			if (boardGlitch > 0.01f)
			{
				// Intermittent sharp electric twitches ("sẹt sẹt giựt giựt")
				float spike = Mathf.Sin(_time * 23.0f) * Mathf.Sin(_time * 53.0f);
				bool firing = Mathf.Abs(spike) > (darkGlitch ? 0.42f : 0.65f);
				if (firing)
				{
					gx = ((float)_glitchRng.NextDouble() - 0.5f) * 26.0f * boardGlitch;
					gy = ((float)_glitchRng.NextDouble() - 0.5f) * 14.0f * boardGlitch;
					alpha = 0.72f + (float)_glitchRng.NextDouble() * 0.28f;
					_holoStyle.BorderColor = new Color(1.0f, 0.14f, 0.36f, 0.98f);
					_holoStyle.BgColor = new Color(0.08f, 0.015f, 0.045f, 0.86f);
					if (darkGlitch && _glitchRng.NextDouble() < 0.38)
						_holoTitleLabel.Text = CorruptTitle(_holoCleanTitle);
				}
				else
				{
					_holoStyle.BorderColor = darkGlitch
						? new Color(0.92f, 0.20f, 0.42f, 0.82f)
						: new Color(0.90f, 0.70f, 0.34f, 0.78f);
					_holoStyle.BgColor = new Color(0.03f, 0.025f, 0.055f, 0.80f);
					_holoTitleLabel.Text = _holoCleanTitle;
				}
				_holoGlitchMat.SetShaderParameter("u_time", _time);
				_holoGlitchMat.SetShaderParameter("u_strength", firing ? boardGlitch : boardGlitch * 0.22f);
				_holoGlitchOverlay.Visible = true;
			}
			else
			{
				_holoStyle.BorderColor = new Color(0.90f, 0.70f, 0.34f, 0.78f);
				_holoStyle.BgColor = new Color(0.03f, 0.03f, 0.06f, 0.78f);
				_holoTitleLabel.Text = _holoCleanTitle;
				_holoGlitchOverlay.Visible = false;
			}

			_holoPanel2D.Modulate = new Color(1, 1, 1, alpha);
			_holoPanel2D.OffsetLeft = (1.0f - _holoPopAnim) * -28.0f + gx;
			_holoPanel2D.OffsetRight = gx;
			_holoPanel2D.OffsetTop = gy;
			_holoPanel2D.OffsetBottom = gy;
		}

		if (_customPropRoot != null)
		{
			_customPropRoot.RotateY(dt * 0.35f);
			_customPropRoot.Position = new Vector3(-0.45f, 1.25f + Mathf.Sin(_time * 1.2f) * 0.12f, -1.2f);
		}

		if (_showHud)
			UpdateHudStatus();
	}

	private void UpdateWorlds(float dt, int mode)
	{
		// Rain + Gothic Archway + Tipped Scales of Justice active in Abyss / Outro
		_rainParticles.Emitting = (mode == 0 || mode == 4);
		_lightPillarsRoot.Visible = (mode == 0 || mode == 4 || mode == 1);
		_scalesRoot.Visible = (mode == 0 || mode == 4);
		if (_scalesRoot.Visible)
		{
			// Scales slowly rock but stay heavily tipped to the selfish side
			float tip = mode == 0 ? -16.0f + Mathf.Sin(_time * 1.35f) * 4.5f : -6.0f + Mathf.Sin(_time * 0.9f) * 3.0f;
			_scalesBeam.RotationDegrees = new Vector3(0, 0, tip);
			_scalesRoot.RotationDegrees = new Vector3(0, Mathf.Sin(_time * 0.45f) * 14.0f, 0);
		}

		// --- World B: 84-Shard Crystal Boundary Wall ---
		bool showWall = (mode == 1 || mode == 2 || mode == 3);
		_wallRoot.Visible = showWall;
		if (showWall)
		{
			if (mode == 1)
			{
				// Tension state: wall intact, pulsing glowing cracks, micro-vibration
				_shatterActive = false;
				_shatterClock = 0.0f;
				float pulse = 0.8f + Mathf.Sin(_time * 7.5f) * 0.45f;
				_shardMat.Emission = _curAccent;
				_shardMat.EmissionEnergyMultiplier = 1.2f + pulse;

				foreach (var s in _shards)
				{
					Vector3 jitter = new(
						Mathf.Sin(_time * 32.0f + s.Phase) * 0.012f,
						Mathf.Cos(_time * 29.0f + s.Phase) * 0.012f,
						0.0f
					);
					s.Node.Position = s.Node.Position.Lerp(s.RestPos + jitter, 1.0f - Mathf.Exp(-8.0f * dt));
					s.Node.Rotation = s.Node.Rotation.Lerp(Vector3.Zero, 1.0f - Mathf.Exp(-8.0f * dt));
				}
			}
			else if (mode == 2 || _shatterActive)
			{
				// Bullet-Time Slow-Motion 3D Shatter!
				// Fast initial burst (0.0 -> 0.45s), then dramatic 0.16x slow-motion drift
				float timeScale = _shatterClock < 0.45f ? 1.55f : 0.16f;
				_shatterClock += dt * timeScale;
				_shardMat.Emission = _curAccent;
				_shardMat.EmissionEnergyMultiplier = 2.6f;

				float t = _shatterClock;
				foreach (var s in _shards)
				{
					Vector3 pos = s.RestPos + s.Velocity * t + new Vector3(0, -1.6f * t * t * 0.35f, 0);
					if (pos.Y < 0.15f) pos.Y = 0.15f;
					s.Node.Position = pos;
					s.Node.Rotation = s.AngularVel * t;
				}
			}
			else if (mode == 3)
			{
				// Time-Stop Void: shards freeze & slowly orbit the Astrolabe in zero-G
				_shardMat.Emission = new Color(0.95f, 0.22f, 0.45f);
				_shardMat.EmissionEnergyMultiplier = 3.2f;
				float orbitLerp = 1.0f - Mathf.Exp(-2.2f * dt);
				foreach (var s in _shards)
				{
					float a = _time * 0.25f + s.Phase;
					Vector3 target = new(
						Mathf.Cos(a) * s.OrbitRadius,
						1.8f + Mathf.Sin(a * 1.3f + s.Phase) * 1.15f,
						Mathf.Sin(a) * s.OrbitRadius - 1.2f
					);
					s.Node.Position = s.Node.Position.Lerp(target, orbitLerp);
					s.Node.RotateX(dt * 0.18f);
					s.Node.RotateY(dt * 0.24f);
				}
			}
		}

		// --- World C: Giant 5-Ring Celestial Astrolabe ---
		float targetAstroScale = mode == 3 ? 0.88f : (mode == 0 || mode == 4 ? 0.62f : 0.48f);
		float astroLerp = 1.0f - Mathf.Exp(-2.4f * dt);
		_astrolabeRoot.Scale = _astrolabeRoot.Scale.Lerp(Vector3.One * targetAstroScale, astroLerp);
		Vector3 targetAstroPos = mode == 3 ? new Vector3(-0.15f, 2.05f, -3.10f) : new Vector3(-0.35f, 2.35f, -4.40f);
		_astrolabeRoot.Position = _astrolabeRoot.Position.Lerp(targetAstroPos, astroLerp);

		_astrolabeGoldMat.Emission = _curAccent;
		_astrolabeGoldMat.EmissionEnergyMultiplier = mode == 3 ? 1.55f : 0.95f;
		_astrolabeCoreMat.Emission = mode == 3 ? new Color(0.88f, 0.16f, 0.38f) : _curPrimary;
		_astrolabeCoreMat.EmissionEnergyMultiplier = mode == 3 ? 2.1f : 1.3f;

		float speedMult = mode == 3 ? 2.1f : 0.75f;
		for (int i = 0; i < _astrolabeRings.Count; i++)
		{
			float dir = (i % 2 == 0) ? 1.0f : -1.0f;
			float sp = (0.22f + i * 0.13f) * speedMult * dir;
			_astrolabeRings[i].RotateX(dt * sp * 0.65f);
			_astrolabeRings[i].RotateY(dt * sp);
			_astrolabeRings[i].RotateZ(dt * sp * 0.40f);
		}
	}

	private void BuildEnvironmentAndLights()
	{
		_env = new Godot.Environment
		{
			BackgroundMode = Godot.Environment.BGMode.Color,
			BackgroundColor = new Color(0.01f, 0.01f, 0.02f),
			AmbientLightSource = Godot.Environment.AmbientSource.Color,
			AmbientLightColor = new Color(0.10f, 0.11f, 0.18f),
			AmbientLightEnergy = 0.55f,
			FogEnabled = true,
			FogMode = Godot.Environment.FogModeEnum.Exponential,
			FogLightColor = _curFog,
			FogDensity = 0.042f,
			GlowEnabled = true,
			GlowIntensity = 0.52f,
			GlowStrength = 0.62f,
			GlowBloom = 0.12f,
			GlowBlendMode = Godot.Environment.GlowBlendModeEnum.Additive
		};
		AddChild(new WorldEnvironment { Environment = _env });

		_keySpot = new SpotLight3D
		{
			Position = new Vector3(2.4f, 5.8f, 4.6f),
			LightEnergy = 2.8f,
			SpotRange = 22.0f,
			SpotAngle = 48.0f
		};
		AddChild(_keySpot);
		_keySpot.LookAt(new Vector3(-0.5f, 1.0f, -1.0f), Vector3.Up);

		_rimLight = new OmniLight3D
		{
			Position = new Vector3(1.5f, 3.0f, -3.2f),
			LightEnergy = 3.2f,
			OmniRange = 16.0f
		};
		AddChild(_rimLight);

		_coreLight = new OmniLight3D
		{
			Position = new Vector3(-0.4f, 2.0f, -1.5f),
			LightEnergy = 2.4f,
			OmniRange = 12.0f
		};
		AddChild(_coreLight);
	}

	private void BuildProceduralNebulaSky()
	{
		string skyCode = @"
shader_type spatial;
render_mode unshaded, cull_front, depth_draw_never;

uniform float u_time = 0.0;
uniform vec4 u_primary_color : source_color = vec4(0.2, 0.4, 0.9, 1.0);
uniform vec4 u_accent_color : source_color = vec4(0.95, 0.7, 0.3, 1.0);

float hash(vec2 p) {
	return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

float noise(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	float a = hash(i);
	float b = hash(i + vec2(1.0, 0.0));
	float c = hash(i + vec2(0.0, 1.0));
	float d = hash(i + vec2(1.0, 1.0));
	return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

void fragment() {
	vec3 dir = normalize(VERTEX);
	vec2 uv = vec2(atan(dir.x, dir.z) * 0.45, dir.y * 2.2);
	float n1 = noise(uv * 2.4 + vec2(u_time * 0.04, u_time * 0.02));
	float n2 = noise(uv * 5.2 - vec2(u_time * 0.07, -u_time * 0.03));
	float nebula = smoothstep(0.28, 0.88, n1 * 0.65 + n2 * 0.35);

	// Glowing eclipse halo behind the stage
	vec3 eclipse_dir = normalize(vec3(-0.12, 0.28, -1.0));
	float d = length(dir - eclipse_dir);
	float ring = smoothstep(0.22, 0.16, d) * smoothstep(0.11, 0.155, d);
	float halo = exp(-d * 4.5) * 0.55;

	// Subtle distant stars
	float star_cell = hash(floor(uv * 65.0));
	float star = step(0.9965, star_cell) * (0.5 + 0.5 * sin(u_time * 2.5 + star_cell * 60.0));

	vec3 col = vec3(0.012, 0.01, 0.024);
	col += u_primary_color.rgb * nebula * 0.34;
	col += u_accent_color.rgb * (ring * 1.9 + halo * 0.65);
	col += vec3(0.95, 0.92, 1.0) * star * 0.9;
	ALBEDO = col;
}
";
		_skyShaderMat = new ShaderMaterial { Shader = new Shader { Code = skyCode } };
		var skySphere = new MeshInstance3D
		{
			Name = "ProceduralNebulaSky",
			Mesh = new SphereMesh { Radius = 36.0f, Height = 72.0f, RadialSegments = 32, Rings = 16 },
			MaterialOverride = _skyShaderMat
		};
		AddChild(skySphere);
	}

	private void BuildMirrorRippleFloor()
	{
		string floorCode = @"
shader_type spatial;
render_mode specular_schlick_ggx;

uniform float u_time = 0.0;
uniform vec4 u_grid_color : source_color = vec4(0.9, 0.7, 0.3, 1.0);
uniform float u_ripple_intensity = 1.0;

void fragment() {
	vec2 p = (UV - 0.5) * 26.0;
	float dist = length(p);
	float fade = exp(-dist * 0.14);

	// Perspective sacred grid
	vec2 g = abs(fract(p * 0.5 - 0.5) - 0.5) / fwidth(p * 0.5);
	float line = 1.0 - min(min(g.x, g.y), 1.0);

	// Expanding concentric raindrop ripples at 3 centers
	float r1 = sin(length(p - vec2(-1.4, -0.8)) * 7.0 - u_time * 4.2) * exp(-length(p - vec2(-1.4, -0.8)) * 0.55);
	float r2 = sin(length(p - vec2(1.8, -2.1)) * 6.5 - u_time * 3.6 + 1.5) * exp(-length(p - vec2(1.8, -2.1)) * 0.50);
	float r3 = sin(length(p - vec2(-0.2, 1.2)) * 8.0 - u_time * 4.8 + 3.1) * exp(-length(p - vec2(-0.2, 1.2)) * 0.65);
	float ripples = clamp((r1 + r2 + r3) * 0.5 + 0.5, 0.0, 1.0);
	float ripple_glow = pow(ripples, 4.0) * u_ripple_intensity * fade;

	vec3 base = vec3(0.018, 0.018, 0.032);
	ALBEDO = base;
	METALLIC = 0.72;
	ROUGHNESS = clamp(0.18 - ripple_glow * 0.10, 0.06, 0.35);
	EMISSION = u_grid_color.rgb * (line * 0.24 * fade + ripple_glow * 0.55);
}
";
		_floorShaderMat = new ShaderMaterial { Shader = new Shader { Code = floorCode } };
		var floor = new MeshInstance3D
		{
			Name = "MirrorRippleFloor",
			Mesh = new PlaneMesh { Size = new Vector2(36, 36) },
			MaterialOverride = _floorShaderMat
		};
		AddChild(floor);
	}

	private void BuildRainAndLightPillars()
	{
		_rainParticles = new CpuParticles3D
		{
			Name = "RainStreaks",
			Position = new Vector3(-0.5f, 6.2f, -1.0f),
			Amount = 140,
			Lifetime = 1.4f,
			Preprocess = 1.0f,
			EmissionShape = CpuParticles3D.EmissionShapeEnum.Box,
			EmissionBoxExtents = new Vector3(6.5f, 0.4f, 5.5f),
			Direction = new Vector3(0.0f, -1.0f, 0.0f),
			Spread = 2.0f,
			Gravity = new Vector3(0.0f, -14.0f, 0.0f),
			InitialVelocityMin = 4.0f,
			InitialVelocityMax = 6.5f,
			Mesh = new BoxMesh { Size = new Vector3(0.012f, 0.42f, 0.012f) }
		};
		_rainParticles.MaterialOverride = new StandardMaterial3D
		{
			AlbedoColor = new Color(0.68f, 0.82f, 1.0f, 0.42f),
			EmissionEnabled = true,
			Emission = new Color(0.55f, 0.75f, 1.0f),
			EmissionEnergyMultiplier = 1.3f,
			Transparency = BaseMaterial3D.TransparencyEnum.Alpha
		};
		AddChild(_rainParticles);

		_emberParticles = new CpuParticles3D
		{
			Name = "FloatingEmbers",
			Position = new Vector3(-0.5f, 1.2f, -1.0f),
			Amount = 90,
			Lifetime = 6.5f,
			Preprocess = 3.0f,
			EmissionShape = CpuParticles3D.EmissionShapeEnum.Box,
			EmissionBoxExtents = new Vector3(5.5f, 2.4f, 4.5f),
			Direction = new Vector3(0.0f, 1.0f, 0.0f),
			Spread = 40.0f,
			Gravity = new Vector3(0.0f, 0.05f, 0.0f),
			InitialVelocityMin = 0.06f,
			InitialVelocityMax = 0.22f,
			Mesh = new SphereMesh { Radius = 0.018f, Height = 0.036f }
		};
		_emberParticles.MaterialOverride = new StandardMaterial3D
		{
			AlbedoColor = new Color(1.0f, 0.85f, 0.55f, 0.9f),
			EmissionEnabled = true,
			Emission = new Color(1.0f, 0.75f, 0.35f),
			EmissionEnergyMultiplier = 3.2f,
			Transparency = BaseMaterial3D.TransparencyEnum.Alpha
		};
		AddChild(_emberParticles);

		// Volumetric-look translucent moonlight pillars + Gothic Archway in background
		_lightPillarsRoot = new Node3D { Name = "LightPillarsAndArch" };
		AddChild(_lightPillarsRoot);
		var pillarMat = new StandardMaterial3D
		{
			AlbedoColor = new Color(0.42f, 0.56f, 0.95f, 0.065f),
			EmissionEnabled = true,
			Emission = new Color(0.35f, 0.48f, 0.92f),
			EmissionEnergyMultiplier = 0.8f,
			Transparency = BaseMaterial3D.TransparencyEnum.Alpha,
			CullMode = BaseMaterial3D.CullModeEnum.Disabled,
			ShadingMode = BaseMaterial3D.ShadingModeEnum.Unshaded
		};
		float[] xs = { -4.4f, -1.8f, 1.2f, 4.0f };
		foreach (float x in xs)
		{
			var beam = new MeshInstance3D
			{
				Mesh = new CylinderMesh { TopRadius = 0.22f, BottomRadius = 0.65f, Height = 9.0f },
				Position = new Vector3(x, 4.5f, -5.6f),
				RotationDegrees = new Vector3(0, 0, -8.0f),
				MaterialOverride = pillarMat
			};
			_lightPillarsRoot.AddChild(beam);
		}

		// Gothic Stone Archway framing the mid-ground
		var archMat = new StandardMaterial3D
		{
			AlbedoColor = new Color(0.06f, 0.055f, 0.09f),
			Roughness = 0.72f,
			Metallic = 0.22f
		};
		var brassMat = new StandardMaterial3D
		{
			AlbedoColor = new Color(0.92f, 0.74f, 0.34f),
			Metallic = 0.90f,
			Roughness = 0.22f,
			EmissionEnabled = true,
			Emission = new Color(0.92f, 0.70f, 0.28f),
			EmissionEnergyMultiplier = 0.95f
		};
		foreach (float ax in new[] { -2.4f, 1.8f })
		{
			_lightPillarsRoot.AddChild(new MeshInstance3D
			{
				Mesh = new BoxMesh { Size = new Vector3(0.42f, 5.2f, 0.42f) },
				Position = new Vector3(ax, 2.6f, -3.8f),
				MaterialOverride = archMat
			});
		}
		_lightPillarsRoot.AddChild(new MeshInstance3D
		{
			Mesh = new TorusMesh { InnerRadius = 1.98f, OuterRadius = 2.22f, Rings = 40, RingSegments = 12 },
			Position = new Vector3(-0.3f, 4.7f, -3.8f),
			RotationDegrees = new Vector3(90, 0, 0),
			MaterialOverride = brassMat
		});

		// Tipped Brass Scales of Justice (Storytelling Metaphor for Beat 1 & 5)
		_scalesRoot = new Node3D { Name = "ScalesOfJustice", Position = new Vector3(0.15f, 1.65f, -1.65f) };
		AddChild(_scalesRoot);
		_scalesRoot.AddChild(new MeshInstance3D
		{
			Mesh = new CylinderMesh { TopRadius = 0.045f, BottomRadius = 0.07f, Height = 2.4f },
			Position = new Vector3(0, -0.45f, 0),
			MaterialOverride = brassMat
		});
		_scalesBeam = new Node3D { Position = new Vector3(0, 0.72f, 0) };
		_scalesRoot.AddChild(_scalesBeam);
		_scalesBeam.AddChild(new MeshInstance3D
		{
			Mesh = new BoxMesh { Size = new Vector3(2.2f, 0.055f, 0.055f) },
			MaterialOverride = brassMat
		});
		foreach (float sx in new[] { -1.0f, 1.0f })
		{
			_scalesBeam.AddChild(new MeshInstance3D
			{
				Mesh = new CylinderMesh { TopRadius = 0.012f, BottomRadius = 0.012f, Height = 0.72f },
				Position = new Vector3(sx, -0.36f, 0),
				MaterialOverride = brassMat
			});
			_scalesBeam.AddChild(new MeshInstance3D
			{
				Mesh = new CylinderMesh { TopRadius = 0.34f, BottomRadius = 0.14f, Height = 0.10f },
				Position = new Vector3(sx, -0.74f, 0),
				MaterialOverride = brassMat
			});
		}
		// Glowing crimson weight on the left pan (selfish side outweighs naive good)
		_scalesBeam.AddChild(new MeshInstance3D
		{
			Mesh = new SphereMesh { Radius = 0.18f, Height = 0.36f },
			Position = new Vector3(-1.0f, -0.58f, 0),
			MaterialOverride = new StandardMaterial3D
			{
				AlbedoColor = new Color(0.95f, 0.22f, 0.38f),
				EmissionEnabled = true,
				Emission = new Color(0.98f, 0.20f, 0.42f),
				EmissionEnergyMultiplier = 2.4f
			}
		});
	}

	private void BuildShatteringBoundaryWall()
	{
		_wallRoot = new Node3D { Name = "CrystalBoundaryWall", Position = new Vector3(-0.35f, 0.0f, -0.8f) };
		AddChild(_wallRoot);

		_shardMat = new StandardMaterial3D
		{
			AlbedoColor = new Color(0.14f, 0.16f, 0.26f, 0.76f),
			Metallic = 0.82f,
			Roughness = 0.12f,
			EmissionEnabled = true,
			Emission = new Color(0.95f, 0.68f, 0.30f),
			EmissionEnergyMultiplier = 1.4f,
			Transparency = BaseMaterial3D.TransparencyEnum.Alpha
		};

		var rng = new Random(2026);
		int cols = 12;
		int rows = 7;
		float cellW = 0.36f;
		float cellH = 0.38f;

		for (int r = 0; r < rows; r++)
		{
			for (int c = 0; c < cols; c++)
			{
				float x = (c - (cols - 1) * 0.5f) * cellW;
				float y = 0.45f + r * cellH;
				Vector3 restPos = new(x, y, 0.0f);

				Mesh mesh = ((r + c) % 2 == 0)
					? new PrismMesh { Size = new Vector3(cellW * 0.92f, cellH * 0.92f, 0.08f) }
					: new BoxMesh { Size = new Vector3(cellW * 0.86f, cellH * 0.86f, 0.07f) };

				var node = new MeshInstance3D
				{
					Mesh = mesh,
					Position = restPos,
					MaterialOverride = _shardMat
				};
				_wallRoot.AddChild(node);

				// Outward radial explosion velocity (stronger near center impact)
				Vector3 dir = (restPos - new Vector3(0, 1.6f, -1.2f)).Normalized();
				float speed = 2.6f + (float)rng.NextDouble() * 3.8f;
				Vector3 vel = new(
					dir.X * speed + ((float)rng.NextDouble() - 0.5f) * 1.4f,
					dir.Y * speed + 1.1f + (float)rng.NextDouble() * 1.6f,
					Mathf.Abs(dir.Z) * speed * 1.25f + (float)rng.NextDouble() * 2.2f
				);
				Vector3 angVel = new(
					((float)rng.NextDouble() - 0.5f) * 8.0f,
					((float)rng.NextDouble() - 0.5f) * 8.0f,
					((float)rng.NextDouble() - 0.5f) * 8.0f
				);

				_shards.Add(new ShatterShard
				{
					Node = node,
					RestPos = restPos,
					Velocity = vel,
					AngularVel = angVel,
					OrbitAxis = Vector3.Up,
					OrbitRadius = 1.9f + (float)rng.NextDouble() * 2.6f,
					Phase = (float)rng.NextDouble() * Mathf.Tau
				});
			}
		}
	}

	private void BuildCelestialAstrolabe()
	{
		_astrolabeRoot = new Node3D
		{
			Name = "CelestialAstrolabe",
			Position = new Vector3(-0.45f, 2.35f, -3.65f)
		};
		AddChild(_astrolabeRoot);

		_astrolabeGoldMat = new StandardMaterial3D
		{
			AlbedoColor = new Color(0.95f, 0.78f, 0.36f),
			Metallic = 0.92f,
			Roughness = 0.18f,
			EmissionEnabled = true,
			Emission = new Color(0.95f, 0.72f, 0.28f),
			EmissionEnergyMultiplier = 1.8f
		};
		_astrolabeCoreMat = new StandardMaterial3D
		{
			AlbedoColor = new Color(1.0f, 0.9f, 0.95f),
			EmissionEnabled = true,
			Emission = new Color(0.55f, 0.35f, 1.0f),
			EmissionEnergyMultiplier = 3.5f
		};

		// Central glowing singularity sphere
		_astrolabeRoot.AddChild(new MeshInstance3D
		{
			Mesh = new SphereMesh { Radius = 0.28f, Height = 0.56f },
			MaterialOverride = _astrolabeCoreMat
		});

		float[] radii = { 0.85f, 1.25f, 1.68f, 2.15f, 2.65f };
		for (int i = 0; i < radii.Length; i++)
		{
			var ringPivot = new Node3D();
			float r = radii[i];
			var torus = new MeshInstance3D
			{
				Mesh = new TorusMesh
				{
					InnerRadius = r - 0.032f,
					OuterRadius = r + 0.032f,
					Rings = 56,
					RingSegments = 14
				},
				MaterialOverride = _astrolabeGoldMat
			};
			ringPivot.AddChild(torus);

			// Add 4 glowing orbital markers on each ring
			for (int m = 0; m < 4; m++)
			{
				float a = m * Mathf.Pi * 0.5f;
				var orb = new MeshInstance3D
				{
					Mesh = new SphereMesh { Radius = 0.055f, Height = 0.11f },
					Position = new Vector3(Mathf.Cos(a) * r, 0, Mathf.Sin(a) * r),
					MaterialOverride = _astrolabeCoreMat
				};
				ringPivot.AddChild(orb);
			}

			ringPivot.RotationDegrees = new Vector3(i * 28.0f, i * 36.0f, i * 19.0f);
			_astrolabeRoot.AddChild(ringPivot);
			_astrolabeRings.Add(ringPivot);
		}
	}

	private void TryLoadDropInGlbProp()
	{
		try
		{
			string propsDir = ProjectSettings.GlobalizePath("res://src/studio/props");
			if (!Directory.Exists(propsDir))
				return;

			string? firstModel = null;
			foreach (string file in Directory.GetFiles(propsDir))
			{
				string ext = Path.GetExtension(file).ToLowerInvariant();
				if (ext == ".glb" || ext == ".gltf")
				{
					firstModel = file;
					break;
				}
			}
			if (firstModel == null)
				return;

			var gltf = new GltfDocument();
			var state = new GltfState();
			Error err = gltf.AppendFromFile(firstModel, state);
			if (err != Error.Ok)
			{
				GD.PushWarning($"[Studio3D] Could not load GLB '{firstModel}': {err}");
				return;
			}

			Node loaded = gltf.GenerateScene(state);
			if (loaded is Node3D prop3D)
			{
				_customPropRoot = new Node3D { Name = "CustomAiPropRoot" };
				_customPropRoot.AddChild(prop3D);
				AddChild(_customPropRoot);
				_loadedPropName = Path.GetFileName(firstModel);
				GD.Print($"[Studio3D] Loaded drop-in AI 3D model: {_loadedPropName}");
			}
		}
		catch (Exception ex)
		{
			GD.PushWarning($"[Studio3D] GLB loader skipped: {ex.Message}");
		}
	}

	private static string CorruptTitle(string src)
	{
		char[] glitchChars = { '#', '%', '/', '_', 'X', '!' };
		char[] arr = src.ToCharArray();
		for (int i = 0; i < arr.Length; i++)
		{
			if (arr[i] != ' ' && (i % 4 == 1))
				arr[i] = glitchChars[i % glitchChars.Length];
		}
		return new string(arr);
	}

	private void BuildHologramBoard3D()
	{
		// Placed on CanvasLayer above 3D fog/glitch so typography is always razor-sharp and never clipped.
		var boardLayer = new CanvasLayer { Layer = 2, Name = "TeachingBoardLayer" };
		AddChild(boardLayer);

		_holoStyle = new StyleBoxFlat
		{
			BgColor = new Color(0.03f, 0.03f, 0.06f, 0.78f),
			BorderColor = new Color(0.90f, 0.70f, 0.34f, 0.78f),
			BorderWidthLeft = 3, BorderWidthRight = 1, BorderWidthTop = 1, BorderWidthBottom = 1,
			CornerRadiusTopLeft = 12, CornerRadiusTopRight = 12,
			CornerRadiusBottomLeft = 12, CornerRadiusBottomRight = 12,
			ContentMarginLeft = 26, ContentMarginRight = 26, ContentMarginTop = 22, ContentMarginBottom = 22
		};

		_holoPanel2D = new PanelContainer();
		_holoPanel2D.AnchorLeft = 0.04f;
		_holoPanel2D.AnchorRight = 0.50f;
		_holoPanel2D.AnchorTop = 0.14f;
		_holoPanel2D.AnchorBottom = 0.72f;
		_holoPanel2D.AddThemeStyleboxOverride("panel", _holoStyle);
		boardLayer.AddChild(_holoPanel2D);

		var vbox = new VBoxContainer();
		vbox.AddThemeConstantOverride("separation", 12);
		_holoPanel2D.AddChild(vbox);

		_holoTagLabel = new Label { Modulate = new Color(0.95f, 0.76f, 0.36f) };
		_holoTagLabel.AddThemeFontSizeOverride("font_size", 16);
		vbox.AddChild(_holoTagLabel);

		_holoTitleLabel = new Label
		{
			AutowrapMode = TextServer.AutowrapMode.WordSmart,
			Modulate = new Color(0.98f, 0.96f, 0.92f)
		};
		_holoTitleLabel.AddThemeFontSizeOverride("font_size", 30);
		vbox.AddChild(_holoTitleLabel);

		_holoAccentBar = new ColorRect { CustomMinimumSize = new Vector2(0, 3) };
		vbox.AddChild(_holoAccentBar);

		_holoBodyLabel = new RichTextLabel
		{
			BbcodeEnabled = true,
			FitContent = true,
			ScrollActive = false,
			SizeFlagsVertical = Control.SizeFlags.ExpandFill
		};
		_holoBodyLabel.AddThemeFontSizeOverride("normal_font_size", 21);
		_holoBodyLabel.AddThemeFontSizeOverride("bold_font_size", 22);
		vbox.AddChild(_holoBodyLabel);

		// Electric CRT / Spark Glitch overlay right over the board during dark/yan beats!
		string boardGlitchShader = @"
shader_type canvas_item;
uniform float u_time = 0.0;
uniform float u_strength = 0.0;

float hash(vec2 p) {
	return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

void fragment() {
	vec2 uv = UV;
	float row = floor(uv.y * 42.0);
	float tick = floor(u_time * 26.0);
	float bar = step(0.86, hash(vec2(row, tick)));
	float spark = step(0.94, hash(vec2(floor(uv.x * 16.0), row + tick)));
	float scan = 0.5 + 0.5 * sin(uv.y * 260.0 + u_time * 24.0);

	vec3 col = mix(vec3(1.0, 0.16, 0.38), vec3(0.75, 0.92, 1.0), spark);
	float alpha = (bar * 0.42 + spark * 0.65 + scan * 0.07) * u_strength;
	COLOR = vec4(col, clamp(alpha, 0.0, 0.72));
}
";
		_holoGlitchMat = new ShaderMaterial { Shader = new Shader { Code = boardGlitchShader } };
		_holoGlitchOverlay = new ColorRect
		{
			Material = _holoGlitchMat,
			MouseFilter = Control.MouseFilterEnum.Ignore,
			Visible = false
		};
		_holoGlitchOverlay.SetAnchorsPreset(Control.LayoutPreset.FullRect);
		_holoPanel2D.AddChild(_holoGlitchOverlay);
	}

	private void BuildCamera()
	{
		_camera = new Camera3D
		{
			Name = "DirectorCamera",
			Fov = _camCurrentFov,
			Near = 0.1f,
			Far = 100.0f,
			Current = true
		};
		AddChild(_camera);
	}

	private void BuildPostProcessAndHud()
	{
		// Post-process full-screen shader (Vignette + Film Grain + Chromatic Aberration Glitch)
		_postLayer = new CanvasLayer { Layer = 1 };
		AddChild(_postLayer);

		string postCode = @"
shader_type canvas_item;
uniform sampler2D screen_tex : hint_screen_texture, filter_linear_mipmap;
uniform float u_time = 0.0;
uniform float u_glitch = 0.0;
uniform float u_vignette = 0.55;

float rand(vec2 co) {
	return fract(sin(dot(co, vec2(12.9898, 78.233))) * 43758.5453);
}

void fragment() {
	vec2 uv = SCREEN_UV;
	float slice = floor(uv.y * 28.0);
	float jitter = (rand(vec2(slice, floor(u_time * 18.0))) - 0.5) * 0.032 * u_glitch;
	float ca = (0.0012 + u_glitch * 0.0085);

	float r = texture(screen_tex, vec2(uv.x + ca + jitter, uv.y)).r;
	float g = texture(screen_tex, vec2(uv.x + jitter * 0.5, uv.y)).g;
	float b = texture(screen_tex, vec2(uv.x - ca + jitter, uv.y)).b;
	vec3 col = vec3(r, g, b);

	// Subtle scanline + film grain
	float scan = sin(uv.y * 540.0) * 0.015 * (0.3 + u_glitch * 2.0);
	float grain = (rand(uv + fract(u_time)) - 0.5) * 0.025;
	col += grain - scan;

	// Cinematic vignette
	float d = distance(uv, vec2(0.5));
	float vig = smoothstep(0.88, 0.25, d);
	col *= mix(1.0, vig, u_vignette);

	COLOR = vec4(col, 1.0);
}
";
		_postShaderMat = new ShaderMaterial { Shader = new Shader { Code = postCode } };
		var postRect = new ColorRect
		{
			Material = _postShaderMat,
			MouseFilter = Control.MouseFilterEnum.Ignore
		};
		postRect.SetAnchorsPreset(Control.LayoutPreset.FullRect);
		_postLayer.AddChild(postRect);

		// HUD & Subtitles above post-process
		_hudLayer = new CanvasLayer { Layer = 2 };
		AddChild(_hudLayer);

		_erisGuideOverlay = new Control { Visible = false, MouseFilter = Control.MouseFilterEnum.Ignore };
		_erisGuideOverlay.SetAnchorsPreset(Control.LayoutPreset.FullRect);
		var guideBox = new Panel();
		guideBox.AnchorLeft = 0.60f; guideBox.AnchorRight = 0.96f;
		guideBox.AnchorTop = 0.10f; guideBox.AnchorBottom = 0.98f;
		guideBox.AddThemeStyleboxOverride("panel", new StyleBoxFlat
		{
			BgColor = new Color(0.65f, 0.38f, 1.0f, 0.08f),
			BorderColor = new Color(0.75f, 0.55f, 1.0f, 0.65f),
			BorderWidthLeft = 2, BorderWidthRight = 2, BorderWidthTop = 2, BorderWidthBottom = 2
		});
		var guideLabel = new Label
		{
			Text = "VÙNG ĐẶT ERIS LIVE2D\n(ghép OBS lớp trên)",
			HorizontalAlignment = HorizontalAlignment.Center,
			VerticalAlignment = VerticalAlignment.Center
		};
		guideLabel.SetAnchorsPreset(Control.LayoutPreset.FullRect);
		guideBox.AddChild(guideLabel);
		_erisGuideOverlay.AddChild(guideBox);
		_hudLayer.AddChild(_erisGuideOverlay);

		_verticalMaskOverlay = new Control { Visible = false, MouseFilter = Control.MouseFilterEnum.Ignore };
		_verticalMaskOverlay.SetAnchorsPreset(Control.LayoutPreset.FullRect);
		var lMask = new ColorRect { Color = new Color(0, 0, 0, 0.75f) };
		lMask.AnchorLeft = 0f; lMask.AnchorRight = 0.34f; lMask.AnchorTop = 0f; lMask.AnchorBottom = 1f;
		var rMask = new ColorRect { Color = new Color(0, 0, 0, 0.75f) };
		rMask.AnchorLeft = 0.66f; rMask.AnchorRight = 1f; rMask.AnchorTop = 0f; rMask.AnchorBottom = 1f;
		_verticalMaskOverlay.AddChild(lMask);
		_verticalMaskOverlay.AddChild(rMask);
		_hudLayer.AddChild(_verticalMaskOverlay);

		_hudPanel = new PanelContainer { Position = new Vector2(18, 18) };
		_hudPanel.AddThemeStyleboxOverride("panel", new StyleBoxFlat
		{
			BgColor = new Color(0.03f, 0.03f, 0.06f, 0.78f),
			BorderColor = new Color(0.90f, 0.70f, 0.34f, 0.65f),
			BorderWidthLeft = 1, BorderWidthRight = 1, BorderWidthTop = 1, BorderWidthBottom = 1,
			CornerRadiusTopLeft = 8, CornerRadiusTopRight = 8, CornerRadiusBottomLeft = 8, CornerRadiusBottomRight = 8,
			ContentMarginLeft = 14, ContentMarginRight = 14, ContentMarginTop = 10, ContentMarginBottom = 10
		});
		_hudStatusLabel = new Label { Modulate = new Color(0.94f, 0.92f, 0.88f) };
		_hudStatusLabel.AddThemeFontSizeOverride("font_size", 14);
		_hudPanel.AddChild(_hudStatusLabel);
		_hudLayer.AddChild(_hudPanel);

		_subtitlePanel = new PanelContainer();
		_subtitlePanel.AnchorLeft = 0.14f; _subtitlePanel.AnchorRight = 0.86f;
		_subtitlePanel.AnchorTop = 0.84f; _subtitlePanel.AnchorBottom = 0.96f;
		_subtitlePanel.AddThemeStyleboxOverride("panel", new StyleBoxFlat
		{
			BgColor = new Color(0.02f, 0.02f, 0.04f, 0.76f),
			BorderColor = new Color(0.90f, 0.70f, 0.34f, 0.48f),
			BorderWidthTop = 2,
			CornerRadiusTopLeft = 10, CornerRadiusTopRight = 10, CornerRadiusBottomLeft = 10, CornerRadiusBottomRight = 10,
			ContentMarginLeft = 24, ContentMarginRight = 24, ContentMarginTop = 14, ContentMarginBottom = 14
		});
		_subtitleLabel = new Label
		{
			HorizontalAlignment = HorizontalAlignment.Center,
			VerticalAlignment = VerticalAlignment.Center,
			AutowrapMode = TextServer.AutowrapMode.WordSmart,
			Modulate = new Color(0.98f, 0.96f, 0.90f)
		};
		_subtitleLabel.AddThemeFontSizeOverride("font_size", 24);
		_subtitlePanel.AddChild(_subtitleLabel);
		_hudLayer.AddChild(_subtitlePanel);
	}

	private void BuildTimeline()
	{
		_beats = new[]
		{
			new StoryBeat(
				Id: "01_rain_abyss",
				DurationSec: 8.5f,
				Emotion: "lazy_deadpan",
				Motion: "tilt_left",
				CamPos: new Vector3(0.95f, 2.25f, 6.20f),
				CamLookAt: new Vector3(-0.85f, 1.65f, -0.80f),
				CamFov: 46.0f,
				PrimaryColor: new Color(0.24f, 0.48f, 0.96f),
				AccentColor: new Color(0.88f, 0.72f, 0.36f),
				FogColor: new Color(0.02f, 0.028f, 0.058f),
				GlitchBurst: 0.25f,
				AmbientGlitch: 0.0f,
				WorldMode: 0,
				BoardTag: "TRIẾT HỌC THỰC DỤNG // TẬP 01",
				BoardTitle: "TẠI SAO NGƯỜI QUÁ TỐT HAY BỊ LỢI DỤNG?",
				BoardLines: new[]
				{
					"• Góc nhìn: [color=#f2c25c]Niccolò Machiavelli[/color]",
					"• Không gian: Vực gương mưa & ánh trăng lạnh",
					"• Câu hỏi: Bạn đang [b]tốt thật[/b], hay chỉ đang [color=#ff6b8b]vô hại[/color]?"
				},
				Subtitle: "\"Bạn tự hào vì mình là người tốt đúng không? Nghe cũng dễ thương đấy… nhưng hơi ngây thơ.\""
			),
			new StoryBeat(
				Id: "02_boundary_tension",
				DurationSec: 9.0f,
				Emotion: "skeptical",
				Motion: "ponder_left",
				CamPos: new Vector3(-0.30f, 1.95f, 4.45f),
				CamLookAt: new Vector3(-1.15f, 1.65f, -0.60f),
				CamFov: 44.0f,
				PrimaryColor: new Color(0.96f, 0.64f, 0.26f),
				AccentColor: new Color(1.0f, 0.42f, 0.24f),
				FogColor: new Color(0.045f, 0.024f, 0.032f),
				GlitchBurst: 0.45f,
				AmbientGlitch: 0.04f,
				WorldMode: 1,
				BoardTag: "LUẬT CHƠI NGẦM // BỨC TƯỜNG RANH GIỚI",
				BoardTitle: "CHI PHÍ LÀM ĐAU BẠN = 0",
				BoardLines: new[]
				{
					"[color=#9ec5ff]Bạn nói:[/color] \"Không sao đâu, mình chịu được.\"",
					"[color=#f2c25c]Não họ ghi nhận:[/color] Vượt ranh giới không phải trả giá.",
					"→ Mỗi lần nhường là một vết nứt trên hàng rào."
				},
				Subtitle: "\"Khi bạn luôn nói 'không sao đâu', não người ta chỉ ghi nhận: chi phí làm tổn thương bạn bằng 0.\""
			),
			new StoryBeat(
				Id: "03_slowmo_shatter",
				DurationSec: 10.0f,
				Emotion: "smirk_disdain",
				Motion: "shake_small",
				CamPos: new Vector3(1.55f, 1.75f, 3.65f),
				CamLookAt: new Vector3(-0.55f, 1.55f, -0.40f),
				CamFov: 52.0f,
				PrimaryColor: new Color(0.95f, 0.36f, 0.28f),
				AccentColor: new Color(1.0f, 0.74f, 0.32f),
				FogColor: new Color(0.052f, 0.018f, 0.034f),
				GlitchBurst: 0.85f,
				AmbientGlitch: 0.08f,
				WorldMode: 2,
				BoardTag: "BULLET-TIME // RANH GIỚI SỤP ĐỔ",
				BoardTitle: "TỰ THÁO HÀNG RÀO",
				BoardLines: new[]
				{
					"[color=#ff6b8b]• Vô hại:[/color] Không thể đáp trả → mặc nhiên bị giẫm.",
					"[color=#f2c25c]• Thiện lương thật:[/color] Có răng nanh nhưng chọn kiềm chế.",
					"→ Đừng tự đập tường rồi trách kẻ khác bước vào."
				},
				Subtitle: "\"Không phải cuộc đời bất công… mà vì bạn tự tháo hết hàng rào rồi trách người ta bước vào.\""
			),
			new StoryBeat(
				Id: "04_astrolabe_yan",
				DurationSec: 9.5f,
				Emotion: "yan_warning",
				Motion: "look_up_soft",
				CamPos: new Vector3(0.45f, 2.05f, 4.15f),
				CamLookAt: new Vector3(-0.55f, 2.05f, -1.55f),
				CamFov: 40.0f,
				PrimaryColor: new Color(0.58f, 0.22f, 0.96f),
				AccentColor: new Color(1.0f, 0.16f, 0.42f),
				FogColor: new Color(0.018f, 0.008f, 0.028f),
				GlitchBurst: 1.0f,
				AmbientGlitch: 0.18f,
				WorldMode: 3,
				BoardTag: "CÂU CHỐT // ĐÓNG BĂNG THỜI GIAN",
				BoardTitle: "HÃY CÓ RĂNG NANH",
				BoardLines: new[]
				{
					"[b]Lòng tốt chỉ đáng giá[/b] khi bạn đủ sức",
					"khiến kẻ khác [color=#ff4d79]phải trả giá[/color] — nhưng chọn không làm.",
					"",
					"[color=#cbb6ff]Còn không… nó chỉ là sự ngoan ngoãn thôi.[/color]"
				},
				Subtitle: "\"Lòng tốt chỉ đáng giá khi bạn có khả năng làm kẻ khác trả giá, nhưng chọn không làm.\""
			),
			new StoryBeat(
				Id: "05_outro_eclipse",
				DurationSec: 8.5f,
				Emotion: "calm",
				Motion: "settle",
				CamPos: new Vector3(1.10f, 2.45f, 6.70f),
				CamLookAt: new Vector3(-0.75f, 1.75f, -0.90f),
				CamFov: 46.0f,
				PrimaryColor: new Color(0.32f, 0.48f, 0.92f),
				AccentColor: new Color(0.88f, 0.74f, 0.44f),
				FogColor: new Color(0.022f, 0.024f, 0.048f),
				GlitchBurst: 0.20f,
				AmbientGlitch: 0.0f,
				WorldMode: 4,
				BoardTag: "ERIS // TRIẾT HỌC 2 GIỜ SÁNG",
				BoardTitle: "ĐÊM NAY NGHĨ THỬ ĐI...",
				BoardLines: new[]
				{
					"Bạn đang [color=#f2c25c]tốt thật[/color],",
					"hay chỉ đang [color=#ff6b8b]sợ bị ghét[/color]?",
					"",
					"[color=#9aa0b8]— Hẹn gặp lại ở tập sau.[/color]"
				},
				Subtitle: "\"Đêm nay nghĩ thử đi. Bạn đang tốt thật, hay chỉ đang sợ bị ghét?\""
			)
		};
	}

	private void TryLoadRenderManifest()
	{
		try
		{
			string? manifestPath = System.Environment.GetEnvironmentVariable("ERIS_STUDIO_MANIFEST");
			if (string.IsNullOrWhiteSpace(manifestPath))
				manifestPath = ProjectSettings.GlobalizePath("res://src/studio/render_manifest.json");
			if (!File.Exists(manifestPath))
				return;

			using var doc = JsonDocument.Parse(File.ReadAllText(manifestPath, Encoding.UTF8));
			var root = doc.RootElement;
			if (root.TryGetProperty("render_mode", out var rm) && rm.ValueKind == JsonValueKind.True)
			{
				_renderMode = true;
				_autoPlay = true;
				_showHud = false;
				_hudPanel.Visible = false;
			}
			if (root.TryGetProperty("show_subtitle", out var ss) && ss.ValueKind == JsonValueKind.False)
			{
				_showSubtitle = false;
				_subtitlePanel.Visible = false;
			}
			if (!root.TryGetProperty("beats", out var beatsEl) || beatsEl.ValueKind != JsonValueKind.Array)
				return;

			int idx = 0;
			var updated = new List<StoryBeat>(_beats);
			foreach (var item in beatsEl.EnumerateArray())
			{
				if (idx >= updated.Count) break;
				StoryBeat b = updated[idx];
				float dur = item.TryGetProperty("duration_sec", out var d) ? (float)d.GetDouble() : b.DurationSec;
				string sub = item.TryGetProperty("subtitle", out var s) && s.ValueKind == JsonValueKind.String ? (s.GetString() ?? b.Subtitle) : b.Subtitle;
				string emo = item.TryGetProperty("emotion", out var e) && e.ValueKind == JsonValueKind.String ? (e.GetString() ?? b.Emotion) : b.Emotion;
				string title = item.TryGetProperty("board_title", out var t) && t.ValueKind == JsonValueKind.String ? (t.GetString() ?? b.BoardTitle) : b.BoardTitle;
				string tag = item.TryGetProperty("board_tag", out var tg) && tg.ValueKind == JsonValueKind.String ? (tg.GetString() ?? b.BoardTag) : b.BoardTag;
				string[] lines = b.BoardLines;
				if (item.TryGetProperty("board_lines", out var bl) && bl.ValueKind == JsonValueKind.Array)
				{
					var ls = new List<string>();
					foreach (var l in bl.EnumerateArray())
						if (l.ValueKind == JsonValueKind.String) ls.Add(l.GetString() ?? "");
					if (ls.Count > 0) lines = ls.ToArray();
				}
				updated[idx] = b with
				{
					DurationSec = Math.Max(1.0f, dur),
					Subtitle = sub,
					Emotion = emo,
					BoardTitle = title,
					BoardTag = tag,
					BoardLines = lines
				};
				idx++;
			}
			_beats = updated.ToArray();
			GD.Print($"[Studio3D v2] Loaded render manifest ({_beats.Length} beats, render_mode={_renderMode}).");
		}
		catch (Exception ex)
		{
			GD.PushWarning($"[Studio3D v2] Manifest load error: {ex.Message}");
		}
	}

	private void ApplyBeat(int index, bool sendUdp)
	{
		if (_beats.Length == 0) return;
		_beatIndex = Math.Clamp(index, 0, _beats.Length - 1);
		_beatElapsed = 0.0f;

		StoryBeat b = _beats[_beatIndex];
		_camTargetPos = b.CamPos;
		_camTargetLook = b.CamLookAt;
		_camTargetFov = b.CamFov;
		_tgtPrimary = b.PrimaryColor;
		_tgtAccent = b.AccentColor;
		_tgtFog = b.FogColor;
		_glitchLevel = Mathf.Max(_glitchLevel, b.GlitchBurst);
		_ambientGlitch = b.AmbientGlitch;

		if (b.WorldMode == 2)
		{
			_shatterActive = true;
			_shatterClock = 0.0f;
		}
		else
		{
			_shatterActive = false;
		}

		_holoPopAnim = 0.0f;
		_holoCleanTitle = b.BoardTitle;
		_holoTagLabel.Text = b.BoardTag;
		_holoTitleLabel.Text = b.BoardTitle;
		_holoBodyLabel.Text = string.Join("\n", b.BoardLines);
		_holoAccentBar.Color = b.AccentColor;
		_subtitleLabel.Text = b.Subtitle;

		if (sendUdp)
			SendLive2DCue(b.Emotion, b.Motion, b.Id);

		UpdateHudStatus();
	}

	private void InitUdpBridge()
	{
		try { _udp = new UdpClient(); }
		catch (Exception ex) { GD.PushWarning($"[Studio3D] UDP init skipped: {ex.Message}"); }
	}

	private void SendLive2DCue(string emotion, string motion, string beatId)
	{
		if (_udp == null) return;
		try
		{
			_udpSeq++;
			var payload = new
			{
				protocol = "eris.stage",
				type = "studio_cue",
				event_id = $"studio3d_{beatId}_{_udpSeq}_{Time.GetTicksMsec()}",
				seq = _udpSeq,
				emotion,
				motion
			};
			byte[] bytes = Encoding.UTF8.GetBytes(JsonSerializer.Serialize(payload));
			_udp.Send(bytes, bytes.Length, Live2DHost, Live2DPort);
		}
		catch (Exception ex)
		{
			GD.PushWarning($"[Studio3D] UDP send error: {ex.Message}");
		}
	}

	private void UpdateHudStatus()
	{
		if (_beats.Length == 0) return;
		StoryBeat b = _beats[_beatIndex];
		string mode = _autoPlay ? "AUTO-PLAY" : "MANUAL";
		_hudStatusLabel.Text =
			$"ERIS 3D STUDIO v2  |  [{mode}]  Beat {_beatIndex + 1}/{_beats.Length}: {b.Id} ({_beatElapsed:0.0}s/{b.DurationSec:0.0}s)\n" +
			$"Live2D UDP -> {Live2DHost}:{Live2DPort} (expr: {b.Emotion})  |  AI Prop: {_loadedPropName}\n" +
			$"[Space] Play  [1-5/←→] Thế giới  [B] Nổ kính  [H] Ẩn HUD  [S] Sub  [G] Khung Eris  [V] 9:16";
	}
}
