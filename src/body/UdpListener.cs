using Godot;
using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;

public partial class UdpListener : Node2D
{
	private sealed class ScheduledBodyTimelineEvent
	{
		public BodyTimelineEvent Event { get; init; }
		public bool Applied { get; set; }
	}

	private PacketPeerUdp _udp = new PacketPeerUdp();
	private int _port = 4242;
	private AnimatedSprite2D _avatar;
	private CharacterBody2D _body;
	private RichTextLabel _label;
	private TextureRect _bubbleFrame;
	private bool _speechBubblePromotedToOverlay;
	private CanvasLayer _speechOverlayLayer;
	private Control _speechOverlayRoot;
	private bool _transientOverlayRefreshQueued;
	private PanelContainer _live2DSpeechBubble;
	private RichTextLabel _live2DSpeechLabel;
	private Label _live2DSpeechStatus;
	private MotionController _motion;
	private LocalBodyAutonomy _bodyAutonomy;
	private string _ttsBodyAudioTurnId = "";
	private int _ttsBodyAudioSegmentCount = 1;
	// UI chỉ hiển thị text đã commit; con trỏ đọc thuộc quyền người dùng.
	// Một lượt speech dài không được tự cuộn/tự biến mất khi người dùng đang đọc.
	private const int LongSpeechImmediateChars = 260;
	private bool _speechIsLong = false;
	private bool _speechIsBeingRead = false;
	private string _lastSpeechBubbleText = "";
	private ulong _lastSpeechBubbleTextAtMs = 0;
	private List<string> _speechSentences = new();
	private int _currentSpeechSentenceIndex = -1;
	private Tween _sentenceHighlightTween;
	private float _lastTtsAudioDurationMs = 0f;
	private bool _ttsAudioIsPlaying = false;
	private static readonly Regex SentenceSplitterRegex = new Regex(
		@"(?<=[.!?…\n])\s+",
		RegexOptions.Compiled
	);
	private ErisProcessManager _processes;
	private UdpDecisionParser _decisionParser = new();

	[Export] public string PythonExecutable = "python";
	[Export] public string VisionScriptPath = "src/vision.py";
	[Export] public bool AutoStartVision = true;
	[Export] public bool AutoRestartVisionOnCrash = true;
	[Export] public bool EnableRemoteCognitionApi = true;
	[Export(PropertyHint.Password)] public string DefaultRemoteApiKey = "";
	[Export] public string RemoteApiProvider = "deepseek";
	[Export] public string RemoteApiBaseUrl = "https://api.deepseek.com";
	[Export] public string RemoteApiModelName = "deepseek-v4-flash";
	[Export] public bool TutorEnabled = true;
	[Export] public bool TutorQuickSearchEnabled = true;
	[Export] public bool TutorResearchEnabled = true;
	[Export] public bool TutorSelfSearchEnabled = true;
	[Export] public bool TutorStaleGuardEnabled = true;
	[Export] public bool TutorPersistResearchMemory = false;
	[ExportGroup("Desktop Overlay")]
	[Export] public bool EnableDesktopOverlayWindow = true;
	[Export] public bool KeepWindowAlwaysOnTop = true;
	[Export] public bool UseBorderlessWindow = true;
	[Export] public bool UseTransparentWindow = true;
	[Export] public bool FillScreenOverlay = true;
	[Export] public bool EnableMousePassthrough = true;
	[Export] public bool LockCharacterPosition = false;

	private float _moveSpeed = 60f;
	private float _moveDir = 1f;
	private int _facingDir = -1;
	private bool _isWalking = false;
	private string _currentAction = "stand";
	private float _velocityY = 0f;
	private bool _isFalling = false;
	private Vector2 _spriteHalfSize; // Lấy từ CollisionShape2D trong _Ready()
	// Climb
	private enum ClimbPhase { None, GoingToWall, Up, Top, TopHold, Down }
	private ClimbPhase _climbPhase = ClimbPhase.None;
	private float _climbUpWallX;    // X của tường leo lên
	private float _climbDownWallX;  // X của tường leo xuống
	private float _climbTopTargetX = float.NaN; // Điểm đích trên mép đỉnh; NaN = đi hết mép như cũ
	private const float ClimbSpeed = 50f;

	private Panel _chatPanel;
	private bool _chatPanelUserPositioned;
	private Panel _characterContextMenu;
	private Button _chatSendButton;
	private Button _chatCloseButton;
	private Button _contextChatButton;
	private Button _contextTouchButton;
	private Button _contextForceSpeakButton;
	private Button _contextInteractButton;
	private Panel _interactPanel;
	private Button _contextConversationHistoryButton;
	private Button _contextSettingsButton;
	private Button _contextExitButton;
	private Button _contextCloseButton;
	private Texture2D _switchOnTexture;
	private Texture2D _switchOffTexture;
	private Texture2D _chatFrameTexture;
	private Texture2D _chatSubmitTexture;
	private Texture2D _chatCloseTexture;
	private Font _depthFontRegular;
	private Font _depthFontBold;
	private LineEdit _chatInput;
	private PacketPeerUdp _chatSend = new PacketPeerUdp();
	// Tự ẩn khung chat sau khi Ngài ngừng tương tác, để màn hình không bị panel
	// nằm lì. Khớp với mô hình "recency" ở backend (autonomous tự sống lại).
	private ulong _chatLastActivityMs = 0;
	[Export] public float ChatAutoHideSeconds = 20f;
	// Bong bóng thoại chỉ hiện khi Eris đang nói; tự ẩn sau khi gõ xong + chừa thời
	// gian đọc. 0 = không tự ẩn (hiện mãi cho tới câu kế tiếp).
	[Export] public float BubbleReadSeconds = 20f;
	private ulong _bubbleHideAtMs = 0;
	private Tween _textTween;
	private static readonly Vector2 CharacterContextMenuMinSize = new(212f, 314f);
	private static readonly Vector2 SettingsPanelMinSize = new(1180f, 680f);

	private readonly Random _rng = new Random();
	private EmotionDebug _latestEmotionDebug;
	private string _latestPrivateMindDebugJson = "";
	private const string PrivateMindStatePath = "user://inner_diary_state.json";
	private const string LegacyPrivateMindStatePath = "user://inner_state_panel.json";
	private Control _bubble;
	private string _latestIdentityRuntimeJson = "";
	private const string IdentityRuntimeStatePath = "user://identity_runtime_state.json";
	private const string LegacyDepthV2StatePath = "user://depth_v2_state.json";
	private const string CharacterScaleStatePath = "user://character_scale.txt";
	private float _characterScale = 1.0f;
	private string _latestHardeningStatusJson = "";
	private string _lastPanelPacketId = "";
	private bool _grabModeArmed = false;
	private bool _isDraggingCharacter = false;
	private bool _visionRestartPending = false;
	private Control _draggingPanel = null;
	private Vector2 _panelDragOffset = Vector2.Zero;
	private Vector2 _dragOffset = Vector2.Zero;
	private Vector2 _lastDragMousePos = Vector2.Zero;
	private Vector2 _previousDragMousePos = Vector2.Zero;
	private double _previousDragSampleAt = 0.0;
	private double _lastDragSampleAt = 0.0;
	private string _nextAction = ""; // Lưu trữ hành động chờ thực thi
	private string _bounceAction = ""; // animation phát tại tường trước khi đổi chiều (loop mãi)
	private float _targetX = float.NaN; // target_x tuyệt đối trên màn hình (NaN = không có mục tiêu)
	private Vector2 _bubbleBasePos; // vị trí gốc của bubble trong không gian local của sprite
	private float _autonomousMoveCooldown = 0f;
	private double _lastRemoteMotionAt = 0.0;
	private readonly List<ScheduledBodyTimelineEvent> _bodyTimelineQueue = new();
	private ulong _bodyTimelineStartedAtMs = 0;
	private ulong _bodyTimelineActiveUntilMs = 0;
	private string _bodyTimelineTurnId = "";

	[Export] public bool EnableAutonomousIdleMovement = true;
	[Export] public float AutonomousIdleMoveMinSeconds = 5.0f;
	[Export] public float AutonomousIdleMoveMaxSeconds = 10.0f;
	[Export(PropertyHint.Range, "0,1,0.01")] public float AutonomousIdleWalkChance = 0.72f;
	[Export(PropertyHint.Range, "0,1,0.01")] public float AutonomousIdleFaceChance = 0.20f;
	[Export] public float AutonomousIdleRemoteCooldownSeconds = 2.5f;
	[Export] public bool EnableBodyAutonomyDebugLog = false;
	[Export] public float ThrowVelocityScale = 7.5f;
	[Export] public float ThrowVerticalBoostScale = 3.5f;
	[Export(PropertyHint.Range, "0,1,0.01")] public float ThrowClingChance = 0.45f;

	// Alias: ánh xạ tên AI hay hallucinate về tên animation thực
	private static readonly Dictionary<string, string> _animAliases = new()
	{
		{ "walk",       "stand_walk" },
		{ "walking",    "stand_walk" },
		{ "run",        "stand_walk" },
		{ "running",    "stand_walk" },
		{ "divide",     "divine" },
		{ "wave",       "stand" },
		{ "idle",       "stand" },
	};

	// Toàn bộ animation hợp lệ trong SpriteFrames
	private static readonly HashSet<string> _validAnimations = new()
	{
		"stand", "sit_down", "sit", "sit_up", "read", "stand_walk",
		"piano", "clone", "divine", "hop", "jump", "sleep", "sad",
		"food", "affection", "climb", "climb_top", "air_swing_l", "air_swing_r",
		"air", "shime", "idle",
	};

	// Đổi font cho TOÀN BỘ UI context-menu (chat, mô hình ngài, private mind, emotion,
	// menu chuột phải, chiều sâu …) bằng cách gắn Theme lên node Control gốc — mọi
	// panel con kế thừa. CHỈ đổi typeface (DefaultFont), KHÔNG đặt DefaultFontSize để
	// giữ nguyên cỡ chữ mỗi panel đã canh, tránh vỡ layout. Không bao giờ ném.
	private void ApplyGlobalUiFontTheme()
	{
		try
		{
			_depthFontRegular ??= LoadDepthFont("Mali-Regular.ttf");
			_depthFontBold ??= LoadDepthFont("Mali-SemiBold.ttf") ?? _depthFontRegular;
			Font def = _depthFontRegular ?? DepthSystemFont();

			var root = GetNodeOrNull<Control>("CanvasLayer/Control");
			if (root == null)
				return;
			var theme = root.Theme ?? new Theme();
			theme.DefaultFont = def;        // chỉ đổi mặt chữ
			root.Theme = theme;             // mọi Control con kế thừa
		}
		catch (Exception ex)
		{
			GD.Print($"[ui font] apply global theme fail: {ex.Message}");
		}
	}

	private static Font LoadDepthFont(string fileName)
	{
		if (string.IsNullOrWhiteSpace(fileName))
			return null;
		return ResourceLoader.Load<Font>($"res://asset/Resource/{fileName}");
	}

	private static Font DepthSystemFont()
	{
		return ThemeDB.FallbackFont;
	}

	public override void _Ready()
	{
		try
		{
			RunLogger.Initialize();
			LoadSettingsState();
			ApplyGlobalUiFontTheme();
			ConfigureDesktopOverlayWindow();
			_udp.Bind(_port);
			_body   = GetNodeOrNull<CharacterBody2D>("AvatarBody") ?? GetNode<CharacterBody2D>("Monika2");
			_avatar = GetNodeOrNull<AnimatedSprite2D>("AvatarBody/Avatar")
				?? GetNodeOrNull<AnimatedSprite2D>("Monika2/Monika")
				?? GetNodeOrNull<AnimatedSprite2D>("Monika2/Avatar")
				?? _body.GetNode<AnimatedSprite2D>("Monika");
			_bubble = GetNodeOrNull<Control>("AvatarBody/Avatar/BubbleContainer")
				?? GetNodeOrNull<Control>("Monika2/Monika/BubbleContainer")
				?? _avatar.GetNode<Control>("BubbleContainer");
			_bubbleFrame = GetNodeOrNull<TextureRect>("AvatarBody/Avatar/BubbleContainer/TextureRect")
				?? GetNodeOrNull<TextureRect>("Monika2/Monika/BubbleContainer/TextureRect");
			_label  = GetNodeOrNull<RichTextLabel>("AvatarBody/Avatar/BubbleContainer/TextureRect/MessageLabel")
				?? GetNodeOrNull<RichTextLabel>("Monika2/Monika/BubbleContainer/TextureRect/MessageLabel")
				?? _bubble.GetNode<RichTextLabel>("TextureRect/MessageLabel");
			_chatPanel = GetNode<Panel>("CanvasLayer/Control/ChatPanel");
			_chatSendButton = GetNode<Button>("CanvasLayer/Control/ChatPanel/HBoxContainer/SendButton");
			_chatCloseButton = GetNode<Button>("CanvasLayer/Control/ChatPanel/HBoxContainer/CloseButton");
			_characterContextMenu = GetNode<Panel>("CanvasLayer/Control/CharacterContextMenu");
			_contextChatButton = GetNode<Button>("CanvasLayer/Control/CharacterContextMenu/VBoxContainer/ChatButton");
			_contextTouchButton = GetNode<Button>("CanvasLayer/Control/CharacterContextMenu/VBoxContainer/TouchButton");
			_contextForceSpeakButton = GetNode<Button>("CanvasLayer/Control/CharacterContextMenu/VBoxContainer/ForceSpeakButton");
			_contextCloseButton = GetNode<Button>("CanvasLayer/Control/CharacterContextMenu/VBoxContainer/CloseButton");
			_characterContextMenu.CustomMinimumSize = CharacterContextMenuMinSize;
			_characterContextMenu.Size = CharacterContextMenuMinSize;
			_characterContextMenu.ZIndex = 100;
			BuildCharacterContextMenuUi();
			InitializeMemoryPanel();
			_settingsPanel = new Panel
			{
				Name = "SettingsPanel",
				Visible = false,
				CustomMinimumSize = SettingsPanelMinSize,
				Size = SettingsPanelMinSize,
				ZIndex = 98,
			};
			GetNode<Control>("CanvasLayer/Control").AddChild(_settingsPanel);
			BuildSettingsPanelUi();
			_chatInput = GetNode<LineEdit>("CanvasLayer/Control/ChatPanel/HBoxContainer/LineEdit");
			BuildChatPanelUi();
			BuildConversationUi();
			_chatSendButton.Pressed += OnSendPressed;
			_chatCloseButton.Pressed += CloseChatPanel;
			_contextChatButton.Pressed += OnContextChatPressed;
			_contextTouchButton.Pressed += OnContextTouchPressed;
			_contextForceSpeakButton.Pressed += OnContextForceSpeakPressed;
			if (_contextConversationHistoryButton != null)
				_contextConversationHistoryButton.Pressed += OnContextConversationHistoryPressed;
			if (_contextSettingsButton != null)
				_contextSettingsButton.Pressed += OnContextSettingsPressed;
			if (_contextExitButton != null)
				_contextExitButton.Pressed += OnContextExitPressed;
			_contextCloseButton.Pressed += CloseCharacterContextMenu;
			_chatInput.TextSubmitted += _ => OnSendPressed();
			_chatInput.TextChanged += _ => MarkChatActivity();
			_chatSend.ConnectToHost("127.0.0.1", 4243);

			// Cho phép kéo-di-chuyển các panel nổi (kéo từ vùng nền, không đụng nút con).
			MakePanelDraggable(_chatPanel);
			MakePanelDraggable(_conversationHistoryPanel);
			MakePanelDraggable(_settingsPanel);
			MakePanelDraggable(_memoryPanel);

			var cs  = GetNodeOrNull<CollisionShape2D>("AvatarBody/CollisionShape2D")
				?? GetNodeOrNull<CollisionShape2D>("Monika2/CollisionShape2D")
				?? _body.GetNode<CollisionShape2D>("CollisionShape2D");

			// Hoist offset của children vào body, rồi reset children về gốc
			Vector2 startPos   = _avatar.GlobalPosition; // (646, 360) theo tscn
			_avatar.Position   = Vector2.Zero;
			cs.Position        = Vector2.Zero;
			_body.GlobalPosition = startPos;

			_spriteHalfSize = ((RectangleShape2D)cs.Shape).Size / 2;
			InitializeCharacterScale();

			// Đặt nhân vật sát đáy màn hình ngay từ đầu, không cần rơi
			Vector2 screenSize = GetViewportRect().Size;
			Vector2 groundedPos = _body.GlobalPosition;
			_bubbleBasePos = _bubble.Position;
			PromoteLegacySpeechBubbleToUiOverlay();
			BuildLive2DSpeechBubble();
			ConfigureLegacySpeechBubbleVisual();
			ConfigureLive2DSpeechBubbleVisual();
			SyncSpeechBubbleMode();
			_motion = new MotionController(null);
			_motion.Configure(_spriteHalfSize, _bubbleBasePos);
			_bodyAutonomy = new LocalBodyAutonomy
			{
				TickMinSeconds = AutonomousIdleMoveMinSeconds,
				TickMaxSeconds = AutonomousIdleMoveMaxSeconds,
				EnableDebugLog = EnableBodyAutonomyDebugLog,
			};
			_motion.PlaceOnFloor(ref groundedPos, screenSize);
			_body.GlobalPosition = groundedPos;
			ResetAutonomousIdleMovementCooldown();
			_velocityY = 0f;
			_isFalling = false;

			// Khởi tạo AudioStreamPlayer
			_processes = new ErisProcessManager(OnVisionProcessStatusChanged, OnVisionProcessUnexpectedExit);
			InitializeLive2DMode();

			// Trạng thái mặc định khi khởi động
			_avatar.Play("stand");
			_label.Text = "Chờ lệnh từ AI...";
			// Khởi động ẩn bong bóng; chỉ hiện khi Eris thực sự nói (xem ApplyTypewriterEffect).
			_bubble.Visible = false;

			_avatar.AnimationFinished += OnBounceAnimationFinished;
			GD.Print($"[Ready] Đang lắng nghe UDP cổng 4242. HalfSize={_spriteHalfSize}");
			if (AutoStartVision)
				StartVisionProcess();
		}
		catch (Exception ex)
		{
			GD.PrintErr($"[FATAL CRASH in _Ready] {ex}");
			throw;
		}
	}

	private void ConfigureDesktopOverlayWindow()
	{
		if (!EnableDesktopOverlayWindow)
			return;

		DisplayServer.WindowSetFlag(DisplayServer.WindowFlags.AlwaysOnTop, KeepWindowAlwaysOnTop);
		DisplayServer.WindowSetFlag(DisplayServer.WindowFlags.Borderless, UseBorderlessWindow);

		DisplayServer.WindowSetFlag(DisplayServer.WindowFlags.Transparent, UseTransparentWindow);
		GetViewport().TransparentBg = UseTransparentWindow;

		if (FillScreenOverlay)
		{
			// Phủ trọn màn hình vật lý (gồm cả vùng taskbar) để Eris bò khắp nơi,
			// kết hợp Borderless + AlwaysOnTop nên vẽ đè cả lên taskbar.
			int screen = DisplayServer.WindowGetCurrentScreen();
			Vector2I screenPos = DisplayServer.ScreenGetPosition(screen);
			Vector2I screenSize = DisplayServer.ScreenGetSize(screen);
			DisplayServer.WindowSetSize(screenSize);
			DisplayServer.WindowSetPosition(screenPos);
		}

		DisplayServer.WindowSetFlag(DisplayServer.WindowFlags.MousePassthrough, false);
		if (EnableMousePassthrough)
			UpdateMousePassthrough();
		else
			ApplyFullMouseCapture();
	}

	private bool _passthroughFullCapture = true;
	private Rect2 _passthroughLastRect = new(Vector2.Zero, Vector2.Zero);
	private bool _windowsNativePassthroughInitialized = false;
	private bool? _windowsNativePassthroughEnabled = null;
	private bool _windowsNativePassthroughFailureLogged = false;
	private ulong _staleOverlayReplayGuardUntilMs = 0;
	private string _shutdownReason = "unknown tree exit";

	private static class NativeWindowPassthrough
	{
		private const int GwlExStyle = -20;
		private const long WS_EX_LAYERED = 0x00080000L;
		private const long WS_EX_TRANSPARENT = 0x00000020L;

		[DllImport("user32.dll", EntryPoint = "GetWindowLongPtrW", SetLastError = true)]
		private static extern IntPtr GetWindowLongPtr64(IntPtr hWnd, int nIndex);

		[DllImport("user32.dll", EntryPoint = "SetWindowLongPtrW", SetLastError = true)]
		private static extern IntPtr SetWindowLongPtr64(IntPtr hWnd, int nIndex, IntPtr newLong);

		[DllImport("user32.dll", EntryPoint = "GetWindowLongW", SetLastError = true)]
		private static extern int GetWindowLong32(IntPtr hWnd, int nIndex);

		[DllImport("user32.dll", EntryPoint = "SetWindowLongW", SetLastError = true)]
		private static extern int SetWindowLong32(IntPtr hWnd, int nIndex, int newLong);

		private static long GetExtendedStyle(IntPtr hWnd)
		{
			return IntPtr.Size == 8
				? GetWindowLongPtr64(hWnd, GwlExStyle).ToInt64()
				: GetWindowLong32(hWnd, GwlExStyle);
		}

		private static void SetExtendedStyle(IntPtr hWnd, long style)
		{
			if (IntPtr.Size == 8)
				SetWindowLongPtr64(hWnd, GwlExStyle, new IntPtr(style));
			else
				SetWindowLong32(hWnd, GwlExStyle, unchecked((int)style));
		}

		public static bool TrySet(bool passthrough)
		{
			if (!RuntimeInformation.IsOSPlatform(OSPlatform.Windows))
				return false;

			try
			{
				long rawHandle = DisplayServer.WindowGetNativeHandle(DisplayServer.HandleType.WindowHandle);
				if (rawHandle == 0)
					return false;

				IntPtr hWnd = new(rawHandle);
				long style = GetExtendedStyle(hWnd);
				long nextStyle = passthrough
					? style | WS_EX_LAYERED | WS_EX_TRANSPARENT
					: style & ~WS_EX_TRANSPARENT;
				if (nextStyle != style)
					SetExtendedStyle(hWnd, nextStyle);
				return true;
			}
			catch (DllNotFoundException)
			{
				return false;
			}
			catch (EntryPointNotFoundException)
			{
				return false;
			}
		}
	}

	private static class NativeMouseReplay
	{
		private const uint MouseEventLeftDown = 0x0002;
		private const uint MouseEventRightDown = 0x0008;
		private const uint MouseEventMiddleDown = 0x0020;

		[DllImport("user32.dll", EntryPoint = "mouse_event")]
		private static extern void MouseEvent(uint flags, uint dx, uint dy, uint data, UIntPtr extraInfo);

		public static bool TryReplayButtonDown(MouseButton button)
		{
			if (!RuntimeInformation.IsOSPlatform(OSPlatform.Windows))
				return false;

			uint flags = button switch
			{
				MouseButton.Left => MouseEventLeftDown,
				MouseButton.Right => MouseEventRightDown,
				MouseButton.Middle => MouseEventMiddleDown,
				_ => 0u,
			};
			if (flags == 0u)
				return false;

			try
			{
				// Chỉ phát lại mouse-down. Mouse-up vật lý kế tiếp sẽ đi xuyên qua
				// overlay sau khi MousePassthrough đã bật, nên vẫn giữ được drag/click
				// tự nhiên ở ứng dụng bên dưới.
				MouseEvent(flags, 0u, 0u, 0u, UIntPtr.Zero);
				return true;
			}
			catch (DllNotFoundException)
			{
				return false;
			}
			catch (EntryPointNotFoundException)
			{
				return false;
			}
		}
	}

	private bool TryForwardStaleOverlayMouseDown(InputEventMouseButton mouseEvent)
	{
		if (!EnableDesktopOverlayWindow
			|| !EnableMousePassthrough
			|| !_passthroughFullCapture
			|| !mouseEvent.Pressed
			|| _draggingPanel != null
			|| _isDraggingCharacter)
		{
			return false;
		}

		// Nếu click thật sự nằm trên UI/nhân vật Eris thì Eris phải nhận nó.
		if (IsMouseOverInteractiveOverlay(mouseEvent.Position))
			return false;

		ulong now = Time.GetTicksMsec();
		if (now < _staleOverlayReplayGuardUntilMs)
			return false;

		// Đây là click đã tới cửa sổ full-screen vì trạng thái hover của frame
		// trước còn capture. Nhả overlay trước rồi phát lại đúng mouse-down xuống
		// ứng dụng phía dưới. Guard ngắn tránh synthetic event tự lặp nếu driver
		// áp dụng window flag chậm.
		UpdateMousePassthrough();
		_staleOverlayReplayGuardUntilMs = now + 80UL;
		return NativeMouseReplay.TryReplayButtonDown(mouseEvent.ButtonIndex);
	}

	private void MarkShutdownReason(string reason)
	{
		if (!string.IsNullOrWhiteSpace(reason))
			_shutdownReason = reason;
	}

	private void TerminateApplication(string reason)
	{
		MarkShutdownReason(reason);
		CloseCharacterContextMenu();
		ShutdownLive2DMode();
		StopRichChatPortal();
		StopVisionProcess();
		try { _udp?.Close(); } catch { }
		try { _chatSend?.Close(); } catch { }
		try { RunLogger.Shutdown(); } catch { }
		GetTree()?.Quit();
		System.Environment.Exit(0);
	}

	public override void _Notification(int what)
	{
		if (what == NotificationWMCloseRequest)
		{
			TerminateApplication("window close request");
		}
	}

	private void UpdateMousePassthrough()
	{
		SyncLive2DInputExclusionRects();
		if (!EnableDesktopOverlayWindow)
			return;

		if (!EnableMousePassthrough)
		{
			ApplyFullMouseCapture();
			return;
		}

		Vector2I screenMouse = DisplayServer.MouseGetPosition();
		// Vị trí chuột dùng để so với GetGlobalRect() của panel phải ở cùng hệ
		// tọa độ viewport. screenMouse - WindowGetPosition() là cách đã kiểm
		// chứng khớp GetGlobalRect(); GetScreenTransform().AffineInverse() có thể
		// lệch (chưa hợp lệ lúc khởi tạo, hoặc gồm transform canvas) khiến điểm
		// chuột rơi ngoài mọi panel -> overlay không capture -> click xuyên qua
		// nút. Đây là nguyên nhân nút thanh điều khiển không bấm được.
		Vector2I windowPos = DisplayServer.WindowGetPosition();
		Vector2 mouse = new(screenMouse.X - windowPos.X, screenMouse.Y - windowPos.Y);

		// Windows dùng polygon passthrough như một window-shape: phần nằm ngoài
		// polygon có thể không được paint. Bubble/panel/canvas transient vì thế
		// bị cắt hoặc nhấp nháy khi vùng capture đổi. Trên Windows ta chỉ toggle
		// hit-testing native; toàn bộ overlay vẫn luôn được render đầy đủ.
		if (RuntimeInformation.IsOSPlatform(OSPlatform.Windows))
		{
			bool mustCapture = _draggingPanel != null
				|| _isDraggingCharacter
				|| IsMouseOverInteractiveOverlay(mouse);
			if (ApplyWindowsGlobalMousePassthrough(!mustCapture))
				return;
		}

		// Fallback cho platform khác (hoặc WinAPI không khả dụng). Khi đang kéo,
		// phải giữ capture đến lúc nhận được mouse release.
		if (_draggingPanel != null || _isDraggingCharacter)
		{
			ApplyFullMouseCapture();
			return;
		}

		Rect2 panelRect = default;
		bool hasPanelRect = false;
		MergeInteractivePanelRects(ref panelRect, ref hasPanelRect);
		if (hasPanelRect)
		{
			ApplyMouseCaptureRect(panelRect);
			return;
		}

		if (ApplyLive2DMousePassthrough())
			return;

		if (TryBuildCharacterMouseCaptureRect(out Rect2 rect))
			ApplyMouseCaptureRect(rect);
	}

	private bool ApplyWindowsGlobalMousePassthrough(bool passthrough)
	{
		if (!RuntimeInformation.IsOSPlatform(OSPlatform.Windows))
			return false;

		if (!_windowsNativePassthroughInitialized)
		{
			// Xoá region shape cũ đúng một lần. Sau điểm này Windows không được
			// quay lại polygon nữa, nếu không paint clipping sẽ xuất hiện lại.
			DisplayServer.WindowSetMousePassthrough(Array.Empty<Vector2>());
			DisplayServer.WindowSetFlag(DisplayServer.WindowFlags.MousePassthrough, false);
			_windowsNativePassthroughInitialized = true;
			_passthroughLastRect = new Rect2(Vector2.Zero, Vector2.Zero);
		}

		if (_windowsNativePassthroughEnabled == passthrough)
		{
			_passthroughFullCapture = !passthrough;
			return true;
		}

		if (!NativeWindowPassthrough.TrySet(passthrough))
		{
			if (!_windowsNativePassthroughFailureLogged)
			{
				_windowsNativePassthroughFailureLogged = true;
				RunLogger.LogErr("[Overlay] Win32 global mouse passthrough unavailable; falling back to Godot region passthrough.");
			}
			return false;
		}

		_windowsNativePassthroughEnabled = passthrough;
		_passthroughFullCapture = !passthrough;
		return true;
	}

	private void ApplyFullMouseCapture()
	{
		// Nếu đang ở native Windows mode, gỡ WS_EX_TRANSPARENT trước. Không
		// được early-return theo cache cũ vì style native mới là nguồn sự thật.
		if (RuntimeInformation.IsOSPlatform(OSPlatform.Windows)
			&& ApplyWindowsGlobalMousePassthrough(false))
			return;

		if (_passthroughFullCapture)
			return;

		DisplayServer.WindowSetMousePassthrough(Array.Empty<Vector2>());
		DisplayServer.WindowSetFlag(DisplayServer.WindowFlags.MousePassthrough, false);
		_passthroughFullCapture = true;
	}

	private bool ApplyMouseCaptureRect(Rect2 rect)
	{
		if (rect.Size.X <= 0f || rect.Size.Y <= 0f)
			return false;

		bool unchanged =
			!_passthroughFullCapture
			&& _passthroughLastRect.Position.DistanceTo(rect.Position) < 2f
			&& _passthroughLastRect.Size.DistanceTo(rect.Size) < 2f;
		if (unchanged)
			return true;

		var region = new[]
		{
			rect.Position,
			rect.Position + new Vector2(rect.Size.X, 0f),
			rect.Position + rect.Size,
			rect.Position + new Vector2(0f, rect.Size.Y),
		};
		DisplayServer.WindowSetFlag(DisplayServer.WindowFlags.MousePassthrough, false);
		DisplayServer.WindowSetMousePassthrough(region);
		_passthroughFullCapture = false;
		_passthroughLastRect = rect;
		return true;
	}

	private bool TryGetInteractivePanelCaptureRect(Vector2 mouse, out Rect2 rect)
	{
		// Chỉ mở khoá panel đang ở dưới con trỏ. Không merge tất cả panel visible,
		// vì khoảng trống giữa chúng phải tiếp tục click xuyên xuống desktop.
		if (TryGetVisibleControlMouseRect(_chatPanel, mouse, out rect)
			|| TryGetVisibleControlMouseRect(_characterContextMenu, mouse, out rect)
			|| TryGetVisibleControlMouseRect(_interactPanel, mouse, out rect)
			|| TryGetVisibleControlMouseRect(_settingsPanel, mouse, out rect)
			|| TryGetVisibleControlMouseRect(_memoryPanel, mouse, out rect)
			|| TryGetVisibleControlMouseRect(_conversationHistoryPanel, mouse, out rect)
			|| TryGetVisibleControlMouseRect(_autonomyGoalsPanel, mouse, out rect)
			|| TryGetVisibleControlMouseRect(_artifactWorkspacePanel, mouse, out rect)
			|| TryGetVisibleControlMouseRect(_plannerReminderToast, mouse, out rect))
			return true;

		// Nếu không tính bubble, Windows vẫn bật WS_EX_TRANSPARENT và chuột
		// đi xuyên qua label dù Godot đã bật ScrollActive/MouseFilter.Stop.
		if (TryGetVisibleControlMouseRect(ActiveSpeechBubble(), mouse, out rect))
			return true;

		rect = default;
		return false;
	}

	private void MergeInteractivePanelRects(ref Rect2 aggregate, ref bool hasRect)
	{
		MergeVisibleControlRect(ref aggregate, ref hasRect, _chatPanel, 4f);
		MergeVisibleControlRect(ref aggregate, ref hasRect, _characterContextMenu, 4f);
		MergeVisibleControlRect(ref aggregate, ref hasRect, _interactPanel, 4f);
		MergeVisibleControlRect(ref aggregate, ref hasRect, _settingsPanel, 4f);
		MergeVisibleControlRect(ref aggregate, ref hasRect, _memoryPanel, 4f);
		MergeVisibleControlRect(ref aggregate, ref hasRect, _conversationHistoryPanel, 4f);
		MergeVisibleControlRect(ref aggregate, ref hasRect, _autonomyGoalsPanel, 4f);
		MergeVisibleControlRect(ref aggregate, ref hasRect, _artifactWorkspacePanel, 4f);
		MergeVisibleControlRect(ref aggregate, ref hasRect, _plannerReminderToast, 4f);
		MergeVisibleControlRect(ref aggregate, ref hasRect, ActiveSpeechBubble(), 4f);
	}

	private bool IsMouseOverInteractiveOverlay(Vector2 mouse)
	{
		if (TryGetInteractivePanelCaptureRect(mouse, out _))
			return true;

		// Live2D chạy trong cửa sổ renderer riêng và tự nhận input. Godot overlay
		// không được chặn vùng Live2D ở phía trên nó.
		if (_isLive2DMode)
			return false;

		if (_body == null)
			return false;

		float pad = 12f;
		Rect2 characterRect = new(
			_body.GlobalPosition - _spriteHalfSize - new Vector2(pad, pad),
			_spriteHalfSize * 2f + new Vector2(pad * 2f, pad * 2f));
		return characterRect.HasPoint(mouse);
	}

	private bool TryBuildCharacterMouseCaptureRect(out Rect2 rect)
	{
		rect = default;
		if (_body == null)
			return false;

		float pad = 12f;
		Vector2 tl = _body.GlobalPosition - _spriteHalfSize - new Vector2(pad, pad);
		Vector2 size = _spriteHalfSize * 2f + new Vector2(pad * 2f, pad * 2f);
		rect = new Rect2(tl, size);

		return true;
	}

	private static bool IsVisibleControlUnderMouse(Control control, Vector2 mouse)
	{
		if (control == null || !GodotObject.IsInstanceValid(control) || !control.Visible || !control.IsVisibleInTree())
			return false;
		return IsMouseOverControl(control, mouse);
	}

	private static bool TryGetVisibleControlMouseRect(Control control, Vector2 mouse, out Rect2 rect)
	{
		rect = default;
		if (control == null || !GodotObject.IsInstanceValid(control) || !control.Visible || !control.IsVisibleInTree())
			return false;

		rect = control.GetGlobalRect();
		if (rect.Size.X <= 0f || rect.Size.Y <= 0f)
			return false;
		return rect.HasPoint(mouse);
	}

	private static void MergeVisibleControlRect(ref Rect2 aggregate, ref bool hasRect, Control control, float grow = 0f)
	{
		if (control == null || !GodotObject.IsInstanceValid(control) || !control.Visible || !control.IsVisibleInTree())
			return;

		Rect2 rect = control.GetGlobalRect();
		if (rect.Size.X <= 0f || rect.Size.Y <= 0f)
			return;
		if (grow > 0f)
			rect = rect.Grow(grow);

		if (hasRect)
			aggregate = aggregate.Merge(rect);
		else
		{
			aggregate = rect;
			hasRect = true;
		}
	}

	public override void _ExitTree()
	{
		RunLogger.Log($"[Lifecycle] _ExitTree: reason={_shutdownReason}");
		ShutdownLive2DMode();
		StopRichChatPortal();
		StopVisionProcess();
		_udp.Close();
		_chatSend.Close();
		RunLogger.Shutdown();
	}


	public override void _Process(double delta)
	{
		try
		{
			float d = (float)delta;
			Vector2 pos = _body.Position;
			Vector2 screenSize = GetViewportRect().Size;
			if (_isLive2DMode)
			{
				SyncLive2DBodyAnchor();
				pos = _body.Position;
			}
			else if (_isDraggingCharacter)
			{
				pos = ClampDraggedPosition(pos, screenSize);
				_body.Position = pos;
			}
			else
			{
				UpdateBodyTimeline();
				_motion.Step(ref pos, screenSize, d);
				_body.Position = pos;
				UpdateLocalBodyAutonomy(d);
			}
			_motion.ApplyVisualState(_avatar, _bubble, _body.Position, screenSize);
			ApplyLive2DBubbleVisualState();
			SyncLegacySpeechBubbleOverlayTransform();
			ClampBubbleToScreen();
			UpdateMousePassthrough();

			UpdateChatPanelAutoHide();
			UpdateBubbleAutoHide();
			TickSettingsPanelRuntimeStatus();
			TickMemoryPanelStatus();
			TickRuntimePresencePanel();
			TickConversationUi();
			TickRichChatPortal();
			TickLiveWorkspaceUi();

			// Một số tick phía trên có thể auto-hide/show panel. Đồng bộ hit-test lần
			// nữa ngay trong cùng frame để không giữ một rectangle click cũ.
			UpdateMousePassthrough();

			while (_udp.GetAvailablePacketCount() > 0)
			{
				string raw = Encoding.UTF8.GetString(_udp.GetPacket());
				if (TryHandleLiveStudioPacket(raw))
                    continue;
                if (HandleLive2DControlPacket(raw))
					continue;
				// V5: nội dung panel không đi vào bộ phân tích thoại/Live2D.
				if (TryHandleWorkspaceLivePacket(raw) || TryHandleWorkspaceDocumentPacket(raw) || TryHandleWorkspaceArtifactPacket(raw))
					continue;
				ForwardPacketToLive2D(raw);
				ParseAndApply(raw);
			}
		}
		catch (Exception ex)
		{
			GD.PrintErr($"[CRASH in _Process] {ex}");
			throw;
		}
	}

	public override void _Input(InputEvent @event)
	{
		if (@event is InputEventKey { Pressed: true, Keycode: Key.Escape })
		{
			if (_chatPanel?.Visible == true)
			{
				CloseChatPanel();
				GetViewport().SetInputAsHandled();
				return;
			}
			if (_conversationHistoryPanel?.Visible == true)
			{
				if (_plannerEditor.Visible) _plannerEditor.Visible = false;
				else CloseConversationHistoryPanel();
				GetViewport().SetInputAsHandled();
				return;
			}
		}
		// Đang kéo một panel: xử lý di chuyển + thả tại đây để kéo mượt kể cả khi
		// con trỏ rời khỏi vùng panel (GuiInput không nhận motion khi ra ngoài).
		if (_draggingPanel != null)
		{
			if (@event is InputEventMouseMotion)
			{
				UpdatePanelDrag();
				GetViewport().SetInputAsHandled();
				return;
			}
			if (@event is InputEventMouseButton panelRelease
				&& panelRelease.ButtonIndex == MouseButton.Left
				&& !panelRelease.Pressed)
			{
				_draggingPanel = null;
				UpdateMousePassthrough();
				GetViewport().SetInputAsHandled();
				return;
			}
		}

		if (@event is InputEventMouseMotion mouseMotion && _isDraggingCharacter)
		{
			UpdateDrag(mouseMotion.Position);
			GetViewport().SetInputAsHandled();
			return;
		}

		if (@event is not InputEventMouseButton mouseEvent)
			return;
		if (_plannerReminderToast?.Visible == true && IsMouseOverControl(_plannerReminderToast, mouseEvent.Position))
			return; // Let the toast's own controls receive the click.

		// Full-screen transparent overlay có thể còn giữ hit-test của frame trước.
		// Nếu một mouse-down lọt vào Eris ở vùng không tương tác, chuyển nó ngay
		// xuống app bên dưới thay vì nuốt mất click đầu tiên.
		if (TryForwardStaleOverlayMouseDown(mouseEvent))
		{
			GetViewport().SetInputAsHandled();
			return;
		}

		if (_grabModeArmed && mouseEvent.ButtonIndex == MouseButton.Left)
		{
			if (mouseEvent.Pressed && IsMouseOverCharacter(mouseEvent.Position))
			{
				BeginDrag(mouseEvent.Position);
				GetViewport().SetInputAsHandled();
				return;
			}

			if (!mouseEvent.Pressed && _isDraggingCharacter)
			{
				EndDrag(mouseEvent.Position);
				GetViewport().SetInputAsHandled();
				return;
			}
		}

		if (!mouseEvent.Pressed)
			return;

		if (mouseEvent.Pressed && (mouseEvent.ButtonIndex == MouseButton.WheelUp || mouseEvent.ButtonIndex == MouseButton.WheelDown))
		{
			if (!TryGetInteractivePanelCaptureRect(mouseEvent.Position, out _) && IsMouseOverCharacter(mouseEvent.Position))
			{
				float delta = mouseEvent.ButtonIndex == MouseButton.WheelUp ? 0.05f : -0.05f;
				AdjustCharacterScale(delta);
				GetViewport().SetInputAsHandled();
				return;
			}
		}

		if (mouseEvent.ButtonIndex == MouseButton.Right)
		{
			if (_grabModeArmed || _isDraggingCharacter)
			{
				CancelGrabMode();
				GetViewport().SetInputAsHandled();
				return;
			}

			if (_characterContextMenu.Visible && IsMouseOverControl(_characterContextMenu, mouseEvent.Position))
			{
				GetViewport().SetInputAsHandled();
				return;
			}
			if (_settingsPanel != null && _settingsPanel.Visible && IsMouseOverControl(_settingsPanel, mouseEvent.Position))
			{
				GetViewport().SetInputAsHandled();
				return;
			}
			if (_memoryPanel != null && _memoryPanel.Visible && IsMouseOverControl(_memoryPanel, mouseEvent.Position))
			{
				GetViewport().SetInputAsHandled();
				return;
			}
			if (_conversationHistoryPanel != null && _conversationHistoryPanel.Visible && IsMouseOverControl(_conversationHistoryPanel, mouseEvent.Position))
			{
				GetViewport().SetInputAsHandled();
				return;
			}
			if (_conversationHistoryPanel != null && _conversationHistoryPanel.Visible)
			{
				CloseConversationHistoryPanel();
				GetViewport().SetInputAsHandled();
				return;
			}

			if (IsMouseOverCharacter(mouseEvent.Position))
			{
				_bodyAutonomy?.RecordUserInteraction();
				ShowCharacterContextMenu(mouseEvent.Position);
				GetViewport().SetInputAsHandled();
				return;
			}

			if (_characterContextMenu.Visible)
			{
				CloseCharacterContextMenu();
				GetViewport().SetInputAsHandled();
			}
			if (_interactPanel != null && _interactPanel.Visible)
			{
				CloseInteractPanel();
				GetViewport().SetInputAsHandled();
			}
			if (_settingsPanel != null && _settingsPanel.Visible)
			{
				CloseSettingsPanel();
				GetViewport().SetInputAsHandled();
			}
			if (_memoryPanel != null && _memoryPanel.Visible)
			{
				CloseMemoryPanel();
				GetViewport().SetInputAsHandled();
			}
			if (_conversationHistoryPanel != null && _conversationHistoryPanel.Visible)
			{
				CloseConversationHistoryPanel();
				GetViewport().SetInputAsHandled();
			}

			return;
		}

		if (
			mouseEvent.ButtonIndex == MouseButton.Left
			&& _characterContextMenu.Visible
			&& !IsMouseOverControl(_characterContextMenu, mouseEvent.Position)
		)
		{
			CloseCharacterContextMenu();
		}

		if (
			mouseEvent.ButtonIndex == MouseButton.Left
			&& _interactPanel != null
			&& _interactPanel.Visible
			&& !IsMouseOverControl(_interactPanel, mouseEvent.Position)
		)
		{
			CloseInteractPanel();
		}

		if (
			mouseEvent.ButtonIndex == MouseButton.Left
			&& _settingsPanel != null
			&& _settingsPanel.Visible
			&& !IsMouseOverControl(_settingsPanel, mouseEvent.Position)
		)
		{
			CloseSettingsPanel();
		}
		if (
			mouseEvent.ButtonIndex == MouseButton.Left
			&& _memoryPanel != null
			&& _memoryPanel.Visible
			&& !IsMouseOverControl(_memoryPanel, mouseEvent.Position)
		)
		{
			CloseMemoryPanel();
		}
		if (
			mouseEvent.ButtonIndex == MouseButton.Left
			&& _conversationHistoryPanel != null
			&& _conversationHistoryPanel.Visible
			&& !IsMouseOverControl(_conversationHistoryPanel, mouseEvent.Position)
		)
		{
			CloseConversationHistoryPanel();
		}
	}

	public override void _UnhandledInput(InputEvent @event)
	{
		if (@event is InputEventMouseButton releaseEvent && releaseEvent.ButtonIndex == MouseButton.Left && !releaseEvent.Pressed && _isDraggingCharacter)
		{
			EndDrag(releaseEvent.Position);
			return;
		}

		if (@event is not InputEventMouseButton mouseEvent || !mouseEvent.Pressed)
			return;

		if (mouseEvent.ButtonIndex == MouseButton.Left && _characterContextMenu.Visible)
		{
			CloseCharacterContextMenu();
		}
	}

	private void MarkChatActivity()
	{
		_chatLastActivityMs = Time.GetTicksMsec();
	}

	private void UpdateChatPanelAutoHide()
	{
		if (_chatPanel == null || !_chatPanel.Visible)
			return;
		if (ChatAutoHideSeconds <= 0f)
			return;
		// Đang soạn, đang chờ backend hoặc Eris đang nói thì giữ panel.
		if (!string.IsNullOrWhiteSpace(_chatInput?.Text)
			|| _runtimePresence.Thinking
			|| _runtimePresence.Speaking)
			return;
		ulong idleMs = Time.GetTicksMsec() - _chatLastActivityMs;
		if (idleMs < (ulong)(ChatAutoHideSeconds * 1000f))
			return;
		CloseChatPanel();
	}

	private void ConfigureLegacySpeechBubbleVisual()
	{
		if (_bubble != null)
		{
			// Bubble phải nhận chuột để scroll được trên desktop overlay.
			// Vùng ngoài bubble vẫn click-through như trước.
			_bubble.MouseFilter = Control.MouseFilterEnum.Pass;
			_bubble.ZIndex = 999;
			_bubble.ZAsRelative = false;
			_bubble.Modulate = Colors.White;
			// Bubble legacy không có header do code dựng như Live2D:
			// thêm nút đóng nhỏ để user thoát chế độ đọc lời dài.
			if (_bubble.GetNodeOrNull<Button>("SpeechCloseButton") == null)
			{
				var closeSpeech = new Button
				{
					Name = "SpeechCloseButton",
					Text = "×",
					TooltipText = "Đóng lời thoại",
					AnchorLeft = 1f,
					AnchorRight = 1f,
					OffsetLeft = -34f,
					OffsetRight = -6f,
					OffsetTop = 6f,
					OffsetBottom = 32f,
					MouseFilter = Control.MouseFilterEnum.Stop,
				};
				closeSpeech.Pressed += () => DismissSpeechBubble();
				_bubble.AddChild(closeSpeech);
			}
		}
		if (_bubbleFrame != null)
		{
			_bubbleFrame.MouseFilter = Control.MouseFilterEnum.Ignore;
			_bubbleFrame.Modulate = Colors.White;
			_bubbleFrame.SelfModulate = Colors.White;
		}
		if (_label != null)
		{
			_label.BbcodeEnabled = true;
			_label.MouseFilter = Control.MouseFilterEnum.Stop;
			_label.ScrollActive = true;
			_label.ScrollFollowing = false;
			_label.AddThemeColorOverride("default_color", new Color(0.34f, 0.29f, 0.34f, 1f));
			_label.AddThemeFontSizeOverride("normal_font_size", 17);
			_label.AddThemeFontSizeOverride("bold_font_size", 17);
			_label.AutowrapMode = TextServer.AutowrapMode.WordSmart;
		}
	}

	private void ConfigureLive2DSpeechBubbleVisual()
	{
		if (_live2DSpeechBubble != null)
		{
			_live2DSpeechBubble.MouseFilter = Control.MouseFilterEnum.Pass;
			_live2DSpeechBubble.ZIndex = 999;
			_live2DSpeechBubble.ZAsRelative = false;
		}
	}

	// The companion bubble is a dedicated presenter, separate from the legacy 2D speech frame.
	private void BuildLive2DSpeechBubble() => BuildCompanionSpeechBubble();

	private Control UiOverlayRoot()
	{
		if (_speechOverlayRoot != null && GodotObject.IsInstanceValid(_speechOverlayRoot))
		{
			if (_speechOverlayLayer != null && GodotObject.IsInstanceValid(_speechOverlayLayer))
			{
				_speechOverlayLayer.Layer = 200;
				_speechOverlayLayer.Visible = true;
			}
			_speechOverlayRoot.Visible = true;
			_speechOverlayRoot.MouseFilter = Control.MouseFilterEnum.Ignore;
			_speechOverlayRoot.ClipContents = false;
			return _speechOverlayRoot;
		}

		_speechOverlayLayer = GetNodeOrNull<CanvasLayer>("SpeechOverlayLayer");
		if (_speechOverlayLayer == null)
		{
			_speechOverlayLayer = new CanvasLayer
			{
				Name = "SpeechOverlayLayer",
				Layer = 200,
			};
			AddChild(_speechOverlayLayer);
		}
		else
		{
			_speechOverlayLayer.Layer = 200;
		}

		_speechOverlayRoot = _speechOverlayLayer.GetNodeOrNull<Control>("Control");
		if (_speechOverlayRoot == null)
		{
			_speechOverlayRoot = new Control
			{
				Name = "Control",
				MouseFilter = Control.MouseFilterEnum.Ignore,
				AnchorLeft = 0f,
				AnchorTop = 0f,
				AnchorRight = 1f,
				AnchorBottom = 1f,
				OffsetLeft = 0f,
				OffsetTop = 0f,
				OffsetRight = 0f,
				OffsetBottom = 0f,
				ClipContents = false,
			};
			_speechOverlayLayer.AddChild(_speechOverlayRoot);
		}

		// Đây là lớp UI tồn tại độc lập với CharacterContextMenu. Không để việc
		// đóng menu vô tình làm mất thinking pill hoặc speech bubble trên Windows.
		_speechOverlayLayer.Layer = 200;
		_speechOverlayLayer.Visible = true;
		_speechOverlayRoot.Visible = true;
		_speechOverlayRoot.MouseFilter = Control.MouseFilterEnum.Ignore;
		_speechOverlayRoot.ClipContents = false;
		return _speechOverlayRoot;
	}

	private void EnsureControlOnCanvasLayer(Control control, int zIndex, bool keepGlobalPosition = true)
	{
		if (control == null)
			return;
		Control root = UiOverlayRoot();
		if (root == null)
			return;

		Vector2 globalPosition = control.GlobalPosition;
		Node parent = control.GetParent();
		if (parent != root)
		{
			parent?.RemoveChild(control);
			root.AddChild(control);
			if (keepGlobalPosition)
				control.GlobalPosition = globalPosition;
		}
		control.ZIndex = zIndex;
		control.ZAsRelative = false;
		root.MoveChild(control, root.GetChildCount() - 1);
	}

	private void ScheduleTransientOverlayRefresh()
	{
		Control root = UiOverlayRoot();
		root?.QueueRedraw();
		_runtimePresenceIndicator?.QueueRedraw();
		_live2DSpeechBubble?.QueueRedraw();
		_bubble?.QueueRedraw();

		// Cập nhật ngay trạng thái click-through theo control vừa hiện/ẩn.
		// Việc này không còn thay đổi polygon nên bubble/indicator không bị cắt render.
		UpdateMousePassthrough();

		if (_transientOverlayRefreshQueued || !IsInsideTree())
			return;
		_transientOverlayRefreshQueued = true;
		CallDeferred(nameof(RefreshTransientOverlaySurfaceDeferred));
	}

	private void RefreshTransientOverlaySurfaceDeferred()
	{
		_transientOverlayRefreshQueued = false;
		if (!IsInsideTree())
			return;

		UiOverlayRoot();
		if (_runtimePresenceIndicator != null && _runtimePresenceIndicator.Visible)
			EnsureControlOnCanvasLayer(_runtimePresenceIndicator, 1000);
		if (_live2DSpeechBubble != null && _live2DSpeechBubble.Visible)
			EnsureControlOnCanvasLayer(_live2DSpeechBubble, 999);
		if (_bubble != null && _bubble.Visible)
			EnsureControlOnCanvasLayer(_bubble, 999);

		_speechOverlayRoot?.QueueRedraw();
		UpdateMousePassthrough();
	}

	private void PromoteLegacySpeechBubbleToUiOverlay()
	{
		if (_speechBubblePromotedToOverlay || _bubble == null)
			return;
		EnsureControlOnCanvasLayer(_bubble, 999);
		_speechBubblePromotedToOverlay = _bubble.GetParent() == UiOverlayRoot();
	}

	private void SyncLegacySpeechBubbleOverlayTransform()
	{
		if (!_speechBubblePromotedToOverlay || _bubble == null || _body == null || _avatar == null || _isLive2DMode)
			return;

		float inheritedScaleX = Mathf.IsZeroApprox(_avatar.Scale.X) ? 1f : _avatar.Scale.X;
		Vector2 motionLocalPosition = _bubble.Position;
		_bubble.Scale = Vector2.One;
		_bubble.GlobalPosition = new Vector2(
			_body.GlobalPosition.X + inheritedScaleX * motionLocalPosition.X,
			_body.GlobalPosition.Y + motionLocalPosition.Y);
		if (_bubble.Visible)
			EnsureControlOnCanvasLayer(_bubble, 999);
	}

	// Ẩn bong bóng thoại sau khi đã nói xong + chừa thời gian đọc, để màn hình
	// không bị khung thoại nằm lì khi Eris im lặng.
	private void UpdateBubbleAutoHide()
	{
		Control activeBubble = ActiveSpeechBubble();
		if (activeBubble == null || !activeBubble.Visible)
			return;
		if (_bubbleHideAtMs == 0 || _speechIsBeingRead || _ttsAudioIsPlaying || _ttsBodyAudioTurnId.Length > 0)
			return;
		if (Time.GetTicksMsec() < _bubbleHideAtMs)
			return;
		HideAllSpeechBubbles();
		_bubbleHideAtMs = 0;
	}

	private void ToggleChatPanel()
	{
		CloseCharacterContextMenu();
		if (_chatPanel?.Visible == true)
			CloseChatPanel();
		else
			OpenChatPanel();
	}

	private void OpenChatPanel()
	{
		if (_chatPanel == null)
			return;
		CloseCharacterContextMenu();
		HideAllSpeechBubbles();
		_bubbleHideAtMs = 0;
		_chatPanel.Visible = true;
		_chatPanel.ZIndex = 1005;
		_chatPanel.MoveToFront();
		UpdateChatPanelLayout();
		UpdateMousePassthrough();
		_chatInput?.GrabFocus();
		MarkChatActivity();
	}

	private void CloseChatPanel()
	{
		if (_chatPanel != null)
			_chatPanel.Visible = false;
		_chatInput?.ReleaseFocus();
		UpdateMousePassthrough();
	}

	private void OnContextChatPressed()
	{
		_bodyAutonomy?.RecordUserInteraction();
		OpenChatPanel();
	}

	private void OnContextTouchPressed()
	{
		CloseCharacterContextMenu();
		_bodyAutonomy?.RecordUserInteraction();
		if (LockCharacterPosition)
		{
			SetSettingsStatus("Vị trí đang khóa. Tắt 'Khóa vị trí' trong Cài đặt để kéo Eris.");
			return;
		}
		_grabModeArmed = true;
	}

	private void OnContextForceSpeakPressed()
	{
		CloseCharacterContextMenu();
		_bodyAutonomy?.RecordUserInteraction();
		SendChatSignal("force_speak");
	}

	private void OnContextExitPressed()
	{
		GD.Print("[Exit] Người dùng yêu cầu thoát ERIS qua context menu.");
		TerminateApplication("context menu exit");
	}

	private void BuildChatPanelUi()
	{
		if (_chatPanel == null || _chatInput == null || _chatSendButton == null || _chatCloseButton == null)
			return;

		_chatFrameTexture = GD.Load<Texture2D>("res://asset/Resource/chatframe.png");
		_chatSubmitTexture = GD.Load<Texture2D>("res://asset/Resource/submitchatframe.png");
		_chatCloseTexture = GD.Load<Texture2D>("res://asset/Resource/exitschatframe.png");

		_chatPanel.AddThemeStyleboxOverride("panel", new StyleBoxTexture
		{
			Texture = _chatFrameTexture,
			TextureMarginLeft = 26f,
			TextureMarginTop = 26f,
			TextureMarginRight = 26f,
			TextureMarginBottom = 26f,
			AxisStretchHorizontal = StyleBoxTexture.AxisStretchMode.Stretch,
			AxisStretchVertical = StyleBoxTexture.AxisStretchMode.Stretch,
			ContentMarginLeft = 14f,
			ContentMarginTop = 14f,
			ContentMarginRight = 14f,
			ContentMarginBottom = 14f,
		});

		if (GetNodeOrNull<HBoxContainer>("CanvasLayer/Control/ChatPanel/HBoxContainer") is { } row)
		{
			row.Alignment = BoxContainer.AlignmentMode.Center;
			row.AddThemeConstantOverride("separation", 12);
			row.OffsetLeft = 12f;
			row.OffsetTop = 12f;
			row.OffsetRight = -12f;
			row.OffsetBottom = -12f;
		}

		_chatInput.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
		_chatInput.Alignment = HorizontalAlignment.Left;
		_chatInput.PlaceholderText = "Nhắn tin với Eris...";
		_chatInput.AddThemeColorOverride("font_color", new Color(0.43f, 0.39f, 0.42f));
		_chatInput.AddThemeColorOverride("font_placeholder_color", new Color(0.64f, 0.60f, 0.63f));

		ConfigureChatActionButton(_chatSendButton, "", _chatSubmitTexture, 22);
		ConfigureChatActionButton(_chatCloseButton, "", _chatCloseTexture, 20);
		_chatSendButton.TooltipText = "Gửi tin nhắn · Enter";
		_chatCloseButton.TooltipText = "Đóng";
		_chatPanel.Visible = false;
		UpdateChatPanelLayout();
	}

	private void UpdateChatPanelLayout()
	{
		if (_chatPanel == null || _chatInput == null || _chatSendButton == null || _chatCloseButton == null || _chatFrameTexture == null)
			return;

		Vector2 viewport = GetViewportRect().Size;
		float usableLeft = 0f;
		float usableTop = 0f;
		float usableRight = viewport.X;
		float usableBottom = viewport.Y;
		try
		{
			int screen = DisplayServer.WindowGetCurrentScreen();
			Rect2I usableScreen = DisplayServer.ScreenGetUsableRect(screen);
			Vector2I overlayScreenPosition = DisplayServer.WindowGetPosition();
			usableLeft = Mathf.Clamp(usableScreen.Position.X - overlayScreenPosition.X, 0f, viewport.X);
			usableTop = Mathf.Clamp(usableScreen.Position.Y - overlayScreenPosition.Y, 0f, viewport.Y);
			usableRight = Mathf.Clamp(usableScreen.Position.X + usableScreen.Size.X - overlayScreenPosition.X, 0f, viewport.X);
			usableBottom = Mathf.Clamp(usableScreen.Position.Y + usableScreen.Size.Y - overlayScreenPosition.Y, 0f, viewport.Y);
			if (usableRight <= usableLeft + 120f || usableBottom <= usableTop + 80f)
			{
				usableLeft = 0f;
				usableTop = 0f;
				usableRight = viewport.X;
				usableBottom = viewport.Y;
			}
		}
		catch (Exception)
		{
			// Backend/window manager không hỗ trợ usable rect: dùng viewport như cũ.
		}

		float usableWidth = Mathf.Max(1f, usableRight - usableLeft);
		float minWidth = Mathf.Min(460f, usableWidth);
		float maxWidth = Mathf.Min(880f, usableWidth);
		float targetWidth = Mathf.Clamp(usableWidth - 28f, minWidth, maxWidth);
		float scale = Mathf.Clamp(targetWidth / 880f, 0.7f, 1f);
		// Keep height stable to avoid squishing the baked-in circular icon in chatframe.png.
		float targetHeight = 64f;
		float outerPadding = Mathf.Clamp(7f * scale, 5f, 7f);
		// Leave room for the decorative "chat" button area baked into the frame texture.
		float leftInset = Mathf.Clamp(72f * scale, 44f, 72f);
		float gap = Mathf.Clamp(8f * scale, 6f, 8f);
		float buttonHeight = Mathf.Clamp(40f * scale, 32f, 40f);
		// Icon removed from ChatPanel; keep layout compact.
		float submitWidth = Mathf.Clamp(88f * scale, 70f, 88f);
		float closeWidth = Mathf.Clamp(40f * scale, 32f, 40f);
		float fontSize = Mathf.Clamp(Mathf.RoundToInt(16f * scale), 12, 16);
		float buttonFontSize = Mathf.Clamp(Mathf.RoundToInt(16f * scale), 12, 16);
		float closeFontSize = Mathf.Clamp(Mathf.RoundToInt(14f * scale), 12, 14);
		float radius = Mathf.Clamp(Mathf.RoundToInt(12f * scale), 9, 12);
		float inputPadding = Mathf.Clamp(12f * scale, 9f, 12f);
		float borderPadding = Mathf.Clamp(2f * scale, 1f, 2f);

		_chatPanel.CustomMinimumSize = new Vector2(targetWidth, targetHeight);
		_chatPanel.Size = new Vector2(targetWidth, targetHeight);
		if (!_chatPanelUserPositioned)
		{
			_chatPanel.Position = new Vector2(
				usableLeft + Mathf.Max(0f, (usableWidth - targetWidth) * 0.5f),
				Mathf.Max(usableTop, usableBottom - targetHeight - 8f));
		}

		if (GetNodeOrNull<HBoxContainer>("CanvasLayer/Control/ChatPanel/HBoxContainer") is { } row)
		{
			row.AddThemeConstantOverride("separation", (int)gap);
			row.OffsetLeft = outerPadding + leftInset;
			row.OffsetTop = outerPadding;
			row.OffsetRight = -outerPadding;
			row.OffsetBottom = -outerPadding;
		}

		_chatInput.CustomMinimumSize = new Vector2(140f, buttonHeight);
		_chatInput.AddThemeFontSizeOverride("font_size", (int)fontSize);
		_chatInput.AddThemeStyleboxOverride("normal", new StyleBoxFlat
		{
			BgColor = new Color(1f, 1f, 1f, 0.98f),
			CornerRadiusTopLeft = (int)radius,
			CornerRadiusTopRight = (int)radius,
			CornerRadiusBottomRight = (int)radius,
			CornerRadiusBottomLeft = (int)radius,
			ContentMarginLeft = inputPadding,
			ContentMarginTop = Mathf.Clamp(9f * scale, 7f, 9f),
			ContentMarginRight = inputPadding,
			ContentMarginBottom = Mathf.Clamp(9f * scale, 7f, 9f),
		});
		_chatInput.AddThemeStyleboxOverride("focus", new StyleBoxFlat
		{
			BgColor = new Color(1f, 1f, 1f, 0.98f),
			BorderColor = new Color(1f, 0.63f, 0.79f, 0.9f),
			BorderWidthLeft = (int)borderPadding,
			BorderWidthTop = (int)borderPadding,
			BorderWidthRight = (int)borderPadding,
			BorderWidthBottom = (int)borderPadding,
			CornerRadiusTopLeft = (int)radius,
			CornerRadiusTopRight = (int)radius,
			CornerRadiusBottomRight = (int)radius,
			CornerRadiusBottomLeft = (int)radius,
			ContentMarginLeft = Mathf.Max(8f, inputPadding - borderPadding),
			ContentMarginTop = Mathf.Max(6f, Mathf.Clamp(9f * scale, 7f, 9f) - borderPadding),
			ContentMarginRight = Mathf.Max(8f, inputPadding - borderPadding),
			ContentMarginBottom = Mathf.Max(6f, Mathf.Clamp(9f * scale, 7f, 9f) - borderPadding),
		});

		ApplyChatButtonLayout(_chatSendButton, "", _chatSubmitTexture, new Vector2(submitWidth, buttonHeight), buttonFontSize, scale);
		ApplyChatButtonLayout(_chatCloseButton, "", _chatCloseTexture, new Vector2(closeWidth, buttonHeight), closeFontSize, scale);
	}

	private void ConfigureChatActionButton(Button button, string text, Texture2D texture, int fontSize)
	{
		if (button == null || texture == null)
			return;

		var style = new StyleBoxTexture
		{
			Texture = texture,
			TextureMarginLeft = 20f,
			TextureMarginTop = 20f,
			TextureMarginRight = 20f,
			TextureMarginBottom = 20f,
			AxisStretchHorizontal = StyleBoxTexture.AxisStretchMode.Stretch,
			AxisStretchVertical = StyleBoxTexture.AxisStretchMode.Stretch,
			ContentMarginLeft = 12f,
			ContentMarginTop = 8f,
			ContentMarginRight = 12f,
			ContentMarginBottom = 8f,
		};

		button.Text = text;
		button.AddThemeStyleboxOverride("normal", style);
		button.AddThemeStyleboxOverride("hover", style);
		button.AddThemeStyleboxOverride("pressed", style);
		button.AddThemeStyleboxOverride("focus", style);
		button.AddThemeColorOverride("font_color", Colors.White);
		button.AddThemeColorOverride("font_hover_color", Colors.White);
		button.AddThemeColorOverride("font_pressed_color", Colors.White);
		button.AddThemeFontSizeOverride("font_size", fontSize);
		button.MouseDefaultCursorShape = Control.CursorShape.PointingHand;
	}

	private void ApplyChatButtonLayout(Button button, string text, Texture2D texture, Vector2 size, float fontSize, float scale)
	{
		if (button == null || texture == null)
			return;

		button.Text = text;
		button.CustomMinimumSize = size;
		button.SizeFlagsHorizontal = Control.SizeFlags.ShrinkCenter;
		button.AddThemeFontSizeOverride("font_size", Mathf.RoundToInt(fontSize));

		// The button textures use 9-slice margins. When the UI scales down, fixed margins can exceed the
		// button height (e.g. 20+20 > 34), which causes the submit button to look "broken".
		float slice = Mathf.Clamp(12f * scale, 8f, 12f);
		slice = Mathf.Min(slice, Mathf.Max(1f, size.X * 0.5f - 1f));
		slice = Mathf.Min(slice, Mathf.Max(1f, size.Y * 0.5f - 1f));

		float contentX = Mathf.Clamp(12f * scale, 8f, 12f);
		float contentY = Mathf.Clamp(8f * scale, 6f, 8f);
		contentX = Mathf.Min(contentX, Mathf.Max(0f, size.X * 0.5f - slice - 1f));
		contentY = Mathf.Min(contentY, Mathf.Max(0f, size.Y * 0.5f - slice - 1f));

		var style = new StyleBoxTexture
		{
			Texture = texture,
			TextureMarginLeft = slice,
			TextureMarginTop = slice,
			TextureMarginRight = slice,
			TextureMarginBottom = slice,
			AxisStretchHorizontal = StyleBoxTexture.AxisStretchMode.Stretch,
			AxisStretchVertical = StyleBoxTexture.AxisStretchMode.Stretch,
			ContentMarginLeft = contentX,
			ContentMarginTop = contentY,
			ContentMarginRight = contentX,
			ContentMarginBottom = contentY,
		};

		button.AddThemeStyleboxOverride("normal", style);
		button.AddThemeStyleboxOverride("hover", style);
		button.AddThemeStyleboxOverride("pressed", style);
		button.AddThemeStyleboxOverride("focus", style);
	}

	private static float GetScaledWidth(Texture2D texture, float targetHeight)
	{
		if (texture == null)
			return targetHeight;

		Vector2 sourceSize = texture.GetSize();
		if (sourceSize.Y <= 0f)
			return targetHeight;

		return sourceSize.X / sourceSize.Y * targetHeight;
	}

	private void BuildCharacterContextMenuUi()
	{
		if (_characterContextMenu == null)
			return;

		var panelStyle = new StyleBoxFlat
		{
			BgColor = new Color(1f, 1f, 1f, 0.9f),
			BorderColor = new Color(1f, 0.76f, 0.86f, 0.95f),
			BorderWidthLeft = 2,
			BorderWidthTop = 2,
			BorderWidthRight = 2,
			BorderWidthBottom = 2,
			CornerRadiusTopLeft = 14,
			CornerRadiusTopRight = 14,
			CornerRadiusBottomRight = 14,
			CornerRadiusBottomLeft = 14,
			ShadowColor = new Color(1f, 0.67f, 0.80f, 0.18f),
			ShadowSize = 7,
			ContentMarginLeft = 0,
			ContentMarginTop = 0,
			ContentMarginRight = 0,
			ContentMarginBottom = 0,
		};
		_characterContextMenu.AddThemeStyleboxOverride("panel", panelStyle);

		if (GetNodeOrNull<VBoxContainer>("CanvasLayer/Control/CharacterContextMenu/VBoxContainer") is { } container)
		{
			container.AddThemeConstantOverride("separation", 6);
			container.OffsetLeft = 6f;
			container.OffsetTop = 8f;
			container.OffsetRight = -6f;
			container.OffsetBottom = -8f;
			if (_contextConversationHistoryButton == null)
			{
				_contextConversationHistoryButton = new Button { Name = "ConversationHistoryButton" };
				container.AddChild(_contextConversationHistoryButton);
				int closeIndex = _contextCloseButton != null ? _contextCloseButton.GetIndex() : container.GetChildCount() - 1;
				container.MoveChild(_contextConversationHistoryButton, Mathf.Max(0, closeIndex));
			}
			if (_contextInteractButton == null)
			{
				_contextInteractButton = new Button { Name = "InteractButton" };
				_contextInteractButton.Pressed += OnContextInteractPressed;
				container.AddChild(_contextInteractButton);
				int closeIndex = _contextCloseButton != null ? _contextCloseButton.GetIndex() : container.GetChildCount() - 1;
				container.MoveChild(_contextInteractButton, Mathf.Max(0, closeIndex));
			}
			if (_contextMemoryButton == null)
			{
				_contextMemoryButton = new Button { Name = "MemoryButton" };
				container.AddChild(_contextMemoryButton);
				int closeIndex = _contextCloseButton != null ? _contextCloseButton.GetIndex() : container.GetChildCount() - 1;
				container.MoveChild(_contextMemoryButton, Mathf.Max(0, closeIndex));
			}
			if (_contextLiveStudioButton == null)
			{
				_contextLiveStudioButton = new Button { Name = "LiveStudioButton" };
				_contextLiveStudioButton.Pressed += OpenLiveStudioPortal;
				container.AddChild(_contextLiveStudioButton);
				container.MoveChild(_contextLiveStudioButton, Mathf.Max(0, _contextCloseButton.GetIndex()));
			}
			if (_contextSettingsButton == null)
			{
				_contextSettingsButton = new Button { Name = "SettingsButton" };
				container.AddChild(_contextSettingsButton);
				int closeIndex = _contextCloseButton != null ? _contextCloseButton.GetIndex() : container.GetChildCount() - 1;
				container.MoveChild(_contextSettingsButton, Mathf.Max(0, closeIndex));
			}
			if (_contextExitButton == null)
			{
				_contextExitButton = new Button { Name = "ExitButton" };
				container.AddChild(_contextExitButton);
				int closeIndex = _contextCloseButton != null ? _contextCloseButton.GetIndex() : container.GetChildCount() - 1;
				container.MoveChild(_contextExitButton, Mathf.Max(0, closeIndex));
			}
			EnsureLive2DContextButton(container);
		}

		ConfigureContextMenuButton(_contextChatButton, "Trò chuyện", "res://asset/Resource/chat.png");
		ConfigureContextMenuButton(_contextTouchButton, "Chạm / kéo / thả", "res://asset/Resource/tought.png");
		ConfigureContextMenuButton(_contextForceSpeakButton, "Nói ngay", "res://asset/Resource/force.png");
		ConfigureContextMenuButton(_contextInteractButton, "Tương tác", "res://asset/Resource/tought.png");
		ConfigureContextMenuButton(_contextConversationHistoryButton, "Lịch sử hội thoại", "res://asset/Resource/chat.png");
		_contextConversationHistoryButton.Visible = true; // Chức năng riêng xem lịch sử & kế hoạch.
		ConfigureContextMenuButton(_contextMemoryButton, "ERIS nhớ gì về bạn", "res://asset/Resource/emotion.png");
		ConfigureContextMenuButton(_contextLiveStudioButton, "TikTok Live Studio", "res://asset/Resource/chat.png");
		ConfigureContextMenuButton(_contextSettingsButton, "Cài đặt", "res://asset/Resource/emotion.png");
		ConfigureContextMenuButton(_contextExitButton, "Thoát ERIS", "res://asset/Resource/exit.png");
		ConfigureContextMenuButton(_contextCloseButton, "Đóng", "res://asset/Resource/exit.png");
	}

	private void ConfigureContextMenuButton(Button button, string text, string iconPath)
	{
		if (button == null)
			return;

		var texture = GD.Load<Texture2D>("res://asset/Resource/button.png");
		var style = new StyleBoxTexture
		{
			Texture = texture,
			TextureMarginLeft = 16f,
			TextureMarginTop = 16f,
			TextureMarginRight = 16f,
			TextureMarginBottom = 16f,
			AxisStretchHorizontal = StyleBoxTexture.AxisStretchMode.Stretch,
			AxisStretchVertical = StyleBoxTexture.AxisStretchMode.Stretch,
			ContentMarginLeft = 40f,
			ContentMarginTop = 6f,
			ContentMarginRight = 10f,
			ContentMarginBottom = 6f,
		};

		button.Text = text;
		button.CustomMinimumSize = new Vector2(0f, 36f);
		button.SizeFlagsHorizontal = Control.SizeFlags.ExpandFill;
		button.Alignment = HorizontalAlignment.Left;
		button.Icon = GD.Load<Texture2D>(iconPath);
		button.IconAlignment = HorizontalAlignment.Left;
		button.ExpandIcon = false;
		button.AddThemeStyleboxOverride("normal", style);
		button.AddThemeStyleboxOverride("hover", style);
		button.AddThemeStyleboxOverride("pressed", style);
		button.AddThemeStyleboxOverride("focus", style);
		button.AddThemeColorOverride("font_color", new Color(0.34f, 0.20f, 0.28f));
		button.AddThemeColorOverride("font_hover_color", new Color(0.34f, 0.20f, 0.28f));
		button.AddThemeColorOverride("font_pressed_color", new Color(0.34f, 0.20f, 0.28f));
		button.AddThemeConstantOverride("h_separation", 8);
		button.AddThemeFontSizeOverride("font_size", 15);
		button.MouseDefaultCursorShape = Control.CursorShape.PointingHand;
	}

	/// <summary>
	/// Format raw snake_case value từ AI thành readable text.
	/// Ví dụ: "trung_tinh" → "trung tính", "kho_chiu" → "khó chịu".
	/// </summary>
	private static string FormatSummaryValue(string raw)
	{
		if (string.IsNullOrWhiteSpace(raw)) return "";
		return raw switch
		{
			"vui"        => "vui",
			"kho_chiu"   => "khó chịu",
			"trung_tinh" => "trung tính",
			_            => raw.Replace('_', ' '),   // fallback: underscore → space
		};
	}

	private Label CreateUiLabel(string text, int fontSize, Color color)
	{
		var label = new Label { Text = text };
		label.AddThemeFontSizeOverride("font_size", fontSize);
		label.AddThemeColorOverride("font_color", color);
		return label;
	}

	private TextureRect CreateDecorTextureRect(Texture2D texture, Vector2 size)
	{
		return new TextureRect
		{
			Texture = texture,
			ExpandMode = TextureRect.ExpandModeEnum.IgnoreSize,
			StretchMode = TextureRect.StretchModeEnum.Scale,
			CustomMinimumSize = size,
			Size = size,
			MouseFilter = Control.MouseFilterEnum.Ignore,
		};
	}

	private TextureButton CreateTextureButton(string path, Action onPressed, Vector2 size)
	{
		var button = new TextureButton
		{
			TextureNormal = GD.Load<Texture2D>(path),
			StretchMode = TextureButton.StretchModeEnum.Scale,
			CustomMinimumSize = size,
			IgnoreTextureSize = true,
			MouseDefaultCursorShape = Control.CursorShape.PointingHand,
		};
		button.Pressed += onPressed;
		return button;
	}

	private Control CreateWindowControlCapsule(Action onMinimize, Action onClose)
	{
		var capsule = new PanelContainer
		{
			CustomMinimumSize = new Vector2(94f, 34f),
			Size = new Vector2(94f, 34f),
		};

		var capsuleStyle = new StyleBoxFlat
		{
			BgColor = new Color(1.00f, 0.94f, 0.97f, 0.88f),
			BorderColor = new Color(0.95f, 0.78f, 0.86f, 0.95f),
			BorderWidthLeft = 1,
			BorderWidthTop = 1,
			BorderWidthRight = 1,
			BorderWidthBottom = 1,
			CornerRadiusTopLeft = 17,
			CornerRadiusTopRight = 17,
			CornerRadiusBottomRight = 17,
			CornerRadiusBottomLeft = 17,
			ContentMarginLeft = 6f,
			ContentMarginTop = 3f,
			ContentMarginRight = 6f,
			ContentMarginBottom = 3f,
			ShadowColor = new Color(0.94f, 0.76f, 0.84f, 0.20f),
			ShadowSize = 1,
		};
		capsule.AddThemeStyleboxOverride("panel", capsuleStyle);

		var row = new HBoxContainer();
		row.SetAnchorsPreset(Control.LayoutPreset.FullRect);
		row.AddThemeConstantOverride("separation", 6);
		capsule.AddChild(row);

		var minimizeButton = CreateWindowControlButton("-", onMinimize, 34f, 16);
		var closeButton = CreateWindowControlButton("x", onClose, 34f, 14);
		row.AddChild(minimizeButton);
		row.AddChild(closeButton);
		return capsule;
	}

	private Button CreateWindowControlButton(string symbol, Action onPressed, float diameter, int fontSize)
	{
		var button = new Button
		{
			Text = symbol,
			CustomMinimumSize = new Vector2(diameter, diameter),
			Size = new Vector2(diameter, diameter),
			MouseDefaultCursorShape = Control.CursorShape.PointingHand,
			Flat = false,
		};

		var normalStyle = new StyleBoxFlat
		{
			BgColor = new Color(1.00f, 1.00f, 1.00f, 0.36f),
			BorderColor = new Color(0.95f, 0.78f, 0.86f, 0.00f),
			BorderWidthLeft = 1,
			BorderWidthTop = 1,
			BorderWidthRight = 1,
			BorderWidthBottom = 1,
			CornerRadiusTopLeft = 14,
			CornerRadiusTopRight = 14,
			CornerRadiusBottomRight = 14,
			CornerRadiusBottomLeft = 14,
			ContentMarginLeft = 0f,
			ContentMarginTop = 0f,
			ContentMarginRight = 0f,
			ContentMarginBottom = 0f,
		};
		var hoverStyle = (StyleBoxFlat)normalStyle.Duplicate();
		hoverStyle.BgColor = new Color(1.00f, 0.98f, 0.99f, 0.92f);
		hoverStyle.BorderColor = new Color(0.96f, 0.66f, 0.79f, 0.55f);
		var pressedStyle = (StyleBoxFlat)hoverStyle.Duplicate();
		pressedStyle.BgColor = new Color(0.99f, 0.93f, 0.96f, 0.98f);
		var focusStyle = (StyleBoxFlat)hoverStyle.Duplicate();
		focusStyle.BorderWidthLeft = 2;
		focusStyle.BorderWidthTop = 2;
		focusStyle.BorderWidthRight = 2;
		focusStyle.BorderWidthBottom = 2;

		button.AddThemeStyleboxOverride("normal", normalStyle);
		button.AddThemeStyleboxOverride("hover", hoverStyle);
		button.AddThemeStyleboxOverride("pressed", pressedStyle);
		button.AddThemeStyleboxOverride("focus", focusStyle);
		button.AddThemeColorOverride("font_color", new Color(0.86f, 0.45f, 0.63f));
		button.AddThemeColorOverride("font_hover_color", new Color(0.90f, 0.40f, 0.62f));
		button.AddThemeColorOverride("font_pressed_color", new Color(0.84f, 0.36f, 0.57f));
		button.AddThemeFontSizeOverride("font_size", fontSize);
		button.Alignment = HorizontalAlignment.Center;
		button.PivotOffset = new Vector2(diameter * 0.5f, diameter * 0.5f);
		button.MouseEntered += () => button.Scale = new Vector2(1.05f, 1.05f);
		button.MouseExited += () => button.Scale = Vector2.One;
		button.Pressed += onPressed;
		return button;
	}

	private void BeginDrag(Vector2 mousePosition)
	{
		if (LockCharacterPosition)
		{
			CancelGrabMode();
			return;
		}
		CloseCharacterContextMenu();
		_bodyAutonomy?.RecordUserInteraction();
		_grabModeArmed = false;
		_isDraggingCharacter = true;
		_dragOffset = _body.GlobalPosition - mousePosition; // Lưu khoảng cách giữa chuột và body để kéo không bị giật.
		_previousDragMousePos = mousePosition;
		_lastDragMousePos = mousePosition;
		_previousDragSampleAt = GetRuntimeSeconds();
		_lastDragSampleAt = GetRuntimeSeconds();
		UpdateMousePassthrough();
		int facing = mousePosition.X >= _body.GlobalPosition.X ? 1 : -1;
		string touchPose = facing >= 0 ? "air_swing_r" : "air_swing_l";
		_motion.ApplyCommand(
			new MotionCommand(
				intent: "pose",
				poseAnimation: touchPose,
				nextAnimation: "",
				bounceAction: "",
				facingDir: facing,
				targetX: -1f),
			_body.Position,
			GetViewportRect().Size);
		SendChatSignal("force_speak");
	}

	private void UpdateDrag(Vector2 mousePosition)
	{
		_previousDragSampleAt = _lastDragSampleAt;
		_previousDragMousePos = _lastDragMousePos;
		_lastDragMousePos = mousePosition;
		_lastDragSampleAt = GetRuntimeSeconds();
		Vector2 targetPosition = ClampDraggedPosition(mousePosition + _dragOffset, GetViewportRect().Size);
		if (_isLive2DMode)
			MoveLive2DWindowForBodyPosition(targetPosition);
		else
			_body.GlobalPosition = targetPosition;
	}

	private void EndDrag(Vector2 mousePosition)
	{
		if (!_isDraggingCharacter)
			return;

		UpdateDrag(mousePosition);
		_isDraggingCharacter = false;
		UpdateMousePassthrough();
		_bodyAutonomy?.RecordRoughHandling();

		double dt = Math.Max(0.016, _lastDragSampleAt - _previousDragSampleAt);
		Vector2 delta = _lastDragMousePos - _previousDragMousePos;
		float impulseX = Mathf.Clamp((float)(delta.X / dt) * ThrowVelocityScale * 0.06f, -760f, 760f);
		float impulseY = Mathf.Clamp((float)(delta.Y / dt) * ThrowVerticalBoostScale * 0.04f, -560f, 320f);
		int facing = impulseX >= 0f ? 1 : -1;
		string airPose = facing >= 0 ? "air_swing_r" : "air_swing_l";
		float clingChance = Mathf.Clamp(ThrowClingChance + (Math.Abs(impulseX) >= 420f ? 0.18f : 0f), 0f, 0.9f);

		_motion.ApplyCommand(
			new MotionCommand(
				intent: "throw",
				poseAnimation: airPose,
				nextAnimation: "",
				bounceAction: "",
				facingDir: facing,
				targetX: -1f,
				impulseX: impulseX,
				impulseY: impulseY,
				clingChance: clingChance),
			_body.Position,
			GetViewportRect().Size);
	}

	private void CancelGrabMode()
	{
		_grabModeArmed = false;
		if (_isDraggingCharacter)
			EndDrag(_lastDragMousePos);
	}

	private void ShowCharacterContextMenu(Vector2 mousePosition)
	{
		UpdateBodyModeButton();
		_characterContextMenu.Visible = true;
		_characterContextMenu.ZIndex = 100;

		// Tự co chiều cao theo số nút thực tế — tránh tràn khi thêm tab mới
		// (vd "Chieu Sau") làm menu cao hơn CharacterContextMenuMinSize cố định.
		float height = CharacterContextMenuMinSize.Y;
		if (GetNodeOrNull<VBoxContainer>("CanvasLayer/Control/CharacterContextMenu/VBoxContainer") is { } menuBox)
		{
			float needed = menuBox.GetCombinedMinimumSize().Y + 16f; // offset top(8)+bottom(8)
			height = Mathf.Max(CharacterContextMenuMinSize.Y, needed);
		}
		float width = CharacterContextMenuMinSize.X;
		if (GetNodeOrNull<VBoxContainer>("CanvasLayer/Control/CharacterContextMenu/VBoxContainer") is { } widthBox)
			width = Mathf.Max(width, widthBox.GetCombinedMinimumSize().X + 12f);
		_characterContextMenu.Size = new Vector2(width, height);

		Vector2 screenSize = GetViewportRect().Size;
		Vector2 menuSize = _characterContextMenu.Size;
		Vector2 clamped = new(
			Mathf.Clamp(mousePosition.X, 0f, Mathf.Max(0f, screenSize.X - menuSize.X)),
			Mathf.Clamp(mousePosition.Y, 0f, Mathf.Max(0f, screenSize.Y - menuSize.Y)));
		clamped = AvoidSpeechBubbleOverlap(clamped, menuSize, screenSize);

		// clamped is in viewport coordinates; the menu's parent can have an offset.
		_characterContextMenu.GlobalPosition = _characterContextMenu.GetCanvasTransform().AffineInverse() * clamped;
		ScheduleTransientOverlayRefresh();
	}

	private Vector2 AvoidSpeechBubbleOverlap(Vector2 menuPosition, Vector2 menuSize, Vector2 screenSize)
	{
		Control bubble = ActiveSpeechBubble();
		if (bubble == null || !bubble.Visible || bubble.Size.X <= 0f || bubble.Size.Y <= 0f)
			return menuPosition;

		Rect2 menuRect = new(menuPosition, menuSize);
		Rect2 bubbleRect = new Rect2(bubble.GlobalPosition, bubble.Size * bubble.Scale.Abs()).Grow(10f);
		if (!menuRect.Intersects(bubbleRect))
			return menuPosition;

		Vector2 rightOfBubble = new(
			bubbleRect.End.X + 10f,
			Mathf.Clamp(menuPosition.Y, 0f, Mathf.Max(0f, screenSize.Y - menuSize.Y)));
		if (rightOfBubble.X + menuSize.X <= screenSize.X)
			return rightOfBubble;

		Vector2 leftOfBubble = new(
			bubbleRect.Position.X - menuSize.X - 10f,
			Mathf.Clamp(menuPosition.Y, 0f, Mathf.Max(0f, screenSize.Y - menuSize.Y)));
		if (leftOfBubble.X >= 0f)
			return leftOfBubble;

		Vector2 belowBubble = new(
			Mathf.Clamp(menuPosition.X, 0f, Mathf.Max(0f, screenSize.X - menuSize.X)),
			bubbleRect.End.Y + 10f);
		if (belowBubble.Y + menuSize.Y <= screenSize.Y)
			return belowBubble;

		return new Vector2(
			Mathf.Clamp(menuPosition.X, 0f, Mathf.Max(0f, screenSize.X - menuSize.X)),
			Mathf.Max(0f, bubbleRect.Position.Y - menuSize.Y - 10f));
	}

	private void CloseCharacterContextMenu()
	{
		if (_characterContextMenu == null)
			return;
		bool wasVisible = _characterContextMenu.Visible;
		_characterContextMenu.Visible = false;
		if (wasVisible)
			ScheduleTransientOverlayRefresh();
	}

	private void InitializeCharacterScale()
	{
		_characterScale = ReadSavedCharacterScale();
		if (_avatar != null)
			ApplyCharacterScale(_characterScale);
	}

	private void AdjustCharacterScale(float delta)
	{
		if (_isLive2DMode)
		{
			SendLive2DScaleDelta(delta);
			return;
		}

		_characterScale = Mathf.Clamp(_characterScale + delta, 0.2f, 3.0f);
		ApplyCharacterScale(_characterScale);
		SaveCharacterScale(_characterScale);
	}

	private void ApplyCharacterScale(float scale)
	{
		_characterScale = Mathf.Clamp(scale, 0.2f, 3.0f);
		if (_avatar != null)
		{
			float flipX = Mathf.Sign(_avatar.Scale.X);
			if (Mathf.IsZeroApprox(flipX)) flipX = 1f;
			_avatar.Scale = new Vector2(flipX * _characterScale, _characterScale);
		}
	}

	private void SaveCharacterScale(float scale)
	{
		try
		{
			string path = ProjectSettings.GlobalizePath(CharacterScaleStatePath);
			Directory.CreateDirectory(Path.GetDirectoryName(path) ?? ".");
			File.WriteAllText(path, scale.ToString("0.000", System.Globalization.CultureInfo.InvariantCulture), Encoding.UTF8);
		}
		catch (Exception ex)
		{
			RunLogger.LogErr($"[Scale] Lỗi lưu character scale: {ex.Message}");
		}
	}

	private float ReadSavedCharacterScale()
	{
		try
		{
			string path = ProjectSettings.GlobalizePath(CharacterScaleStatePath);
			if (File.Exists(path))
			{
				string text = File.ReadAllText(path, Encoding.UTF8).Trim();
				if (float.TryParse(text, System.Globalization.NumberStyles.Float, System.Globalization.CultureInfo.InvariantCulture, out float val))
					return Mathf.Clamp(val, 0.2f, 3.0f);
			}
		}
		catch
		{
		}
		return 1.0f;
	}

	private bool IsMouseOverCharacter(Vector2 mousePosition)
	{
		if (IsMouseOverLive2DWindow(mousePosition))
			return true;

		Vector2 halfSize = _spriteHalfSize * _characterScale;
		Rect2 hitRect = new(_body.GlobalPosition - halfSize, halfSize * 2f);
		return hitRect.HasPoint(mousePosition);
	}

	private bool IsMouseOverLive2DWindow(Vector2 mousePosition)
	{
		if (!_isLive2DMode || !_hasLive2DWindowRect)
			return false;

		Vector2 start = Live2DScreenToViewport(_live2DWindowRectScreen.Position);
		Vector2 end = Live2DScreenToViewport(_live2DWindowRectScreen.End);
		Rect2 liveRect = new(start, end - start);
		return liveRect.Grow(8f).HasPoint(mousePosition);
	}

	private static bool IsMouseOverControl(Control control, Vector2 mousePosition)
	{
		// Tính theo Scale để hit-test khớp với vùng vẽ thực (tránh đóng panel nhầm
		// khi panel được phóng to bằng Scale).
		Rect2 rect = new(control.GlobalPosition, control.Size * control.Scale);
		return rect.HasPoint(mousePosition);
	}

	// Cho phép kéo-di-chuyển một panel: nhấn vào vùng nền (không phải nút con) để bắt đầu kéo.
	private void MakePanelDraggable(Control panel)
	{
		if (panel == null)
			return;
		panel.MouseFilter = Control.MouseFilterEnum.Stop;
		panel.GuiInput += @event => OnPanelGuiInput(panel, @event);
	}

	private void OnPanelGuiInput(Control panel, InputEvent @event)
	{
		if (@event is InputEventMouseButton mb && mb.ButtonIndex == MouseButton.Left && mb.Pressed)
		{
			if (!CanStartPanelDrag(panel, mb.Position))
				return;
			_draggingPanel = panel;
			_panelDragOffset = panel.GetGlobalMousePosition() - panel.GlobalPosition;
			if (panel == _conversationHistoryPanel)
				_conversationHistoryUserPositioned = true;
			if (panel == _chatPanel)
				_chatPanelUserPositioned = true;
			UpdateMousePassthrough();
			panel.AcceptEvent();
		}
	}

	private bool CanStartPanelDrag(Control panel, Vector2 localPosition)
	{
		if (panel == _conversationHistoryPanel)
			return localPosition.Y <= 72f;
		return true;
	}

	private void UpdatePanelDrag()
	{
		if (_draggingPanel == null)
			return;
		Vector2 target = _draggingPanel.GetGlobalMousePosition() - _panelDragOffset;
		Vector2 screen = GetViewportRect().Size;
		target.X = Mathf.Clamp(target.X, 0f, Mathf.Max(0f, screen.X - _draggingPanel.Size.X));
		target.Y = Mathf.Clamp(target.Y, 0f, Mathf.Max(0f, screen.Y - _draggingPanel.Size.Y));
		_draggingPanel.GlobalPosition = target;
	}

	private Vector2 ClampDraggedPosition(Vector2 desiredGlobalPosition, Vector2 screenSize)
	{
		return new Vector2(
			Mathf.Clamp(desiredGlobalPosition.X, _spriteHalfSize.X, screenSize.X - _spriteHalfSize.X),
			Mathf.Clamp(desiredGlobalPosition.Y, _spriteHalfSize.Y, screenSize.Y - _spriteHalfSize.Y));
	}

	private void OnSendPressed()
	{
		string msg = _chatInput.Text.Trim();
		if (string.IsNullOrEmpty(msg)) return;
		_chatInput.Text = "";
		SendUserChatMessage(msg);
		CloseChatPanel();
	}

	private void SendUserChatMessage(string msg)
	{
		if (string.IsNullOrWhiteSpace(msg)) return;
		_bodyAutonomy?.RecordUserInteraction();
		MarkChatActivity();
		RecordConversationUserMessage(msg);
		// JsonSerializer.Serialize(msg) để escape chuỗi. Không tự nối raw string ngu ngốc
		string payload = $"{{\"type\":\"chat\",\"message\":{JsonSerializer.Serialize(msg)}}}";
		_chatSend.PutPacket(Encoding.UTF8.GetBytes(payload));
		// Preserve chat -> chat_end independently of window visibility.
		SendChatSignal("chat_end");
	}

	private void SendChatSignal(string type)
	{
		string payload = $"{{\"type\":\"{type}\"}}";
		_chatSend.PutPacket(Encoding.UTF8.GetBytes(payload));
	}

	private void OnContextInteractPressed()
	{
		_bodyAutonomy?.RecordUserInteraction();
		Vector2 menuPos = _characterContextMenu != null ? _characterContextMenu.Position : GetViewport().GetMousePosition();
		CloseCharacterContextMenu();
		ShowInteractPanel(menuPos);
	}

	private void EnsureInteractPanel()
	{
		if (_interactPanel != null)
			return;
		var parent = GetNode<Control>("CanvasLayer/Control");
		_interactPanel = new Panel
		{
			Name = "InteractPanel",
			Visible = false,
			Size = new Vector2(204f, 308f),
			CustomMinimumSize = new Vector2(204f, 308f),
			ZIndex = 102,
			MouseFilter = Control.MouseFilterEnum.Stop,
		};
		_interactPanel.AddThemeStyleboxOverride("panel", new StyleBoxFlat
		{
			BgColor = new Color(1.00f, 0.96f, 0.98f, 0.96f),
			BorderColor = new Color(0.95f, 0.72f, 0.82f, 0.95f),
			BorderWidthLeft = 2, BorderWidthTop = 2, BorderWidthRight = 2, BorderWidthBottom = 2,
			CornerRadiusTopLeft = 16, CornerRadiusTopRight = 16,
			CornerRadiusBottomLeft = 16, CornerRadiusBottomRight = 16,
			ShadowColor = new Color(0.75f, 0.35f, 0.55f, 0.22f),
			ShadowSize = 8,
		});
		var vbox = new VBoxContainer();
		vbox.SetAnchorsPreset(Control.LayoutPreset.FullRect);
		vbox.OffsetLeft = 8f;
		vbox.OffsetTop = 8f;
		vbox.OffsetRight = -8f;
		vbox.OffsetBottom = -8f;
		vbox.AddThemeConstantOverride("separation", 6);
		_interactPanel.AddChild(vbox);

		(string Label, string Action)[] items = {
			("Xoa đầu", "pat_head"),
			("Chỉnh mũ phù thủy", "adjust_hat"),
			("Chọc má", "poke_cheek"),
			("Chạm tay", "hold_hand"),
			("Vỗ vai", "tap_shoulder"),
			("Ôm nhẹ", "gentle_hug"),
			("Vượt ranh giới", "boundary_cross"),
		};
		foreach (var item in items)
		{
			string actionKey = item.Action;
			var btn = new Button { Text = item.Label };
			ConfigureContextMenuButton(btn, item.Label, "res://asset/Resource/tought.png");
			btn.Pressed += () => SendBodyInteraction(actionKey);
			vbox.AddChild(btn);
		}
		parent.AddChild(_interactPanel);
	}

	private void ShowInteractPanel(Vector2 nearPos)
	{
		EnsureInteractPanel();
		Vector2 screen = GetViewportRect().Size;
		float x = Mathf.Clamp(nearPos.X, 12f, Mathf.Max(12f, screen.X - _interactPanel.Size.X - 12f));
		float y = Mathf.Clamp(nearPos.Y, 12f, Mathf.Max(12f, screen.Y - _interactPanel.Size.Y - 12f));
		_interactPanel.Position = new Vector2(x, y);
		_interactPanel.Visible = true;
		_interactPanel.MoveToFront();
		UpdateMousePassthrough();
	}

	private void CloseInteractPanel()
	{
		if (_interactPanel != null)
			_interactPanel.Visible = false;
		UpdateMousePassthrough();
	}

	private void SendBodyInteraction(string action)
	{
		if (string.IsNullOrWhiteSpace(action))
			return;
		CloseInteractPanel();
		_bodyAutonomy?.RecordUserInteraction();
		string payload = $"{{\"type\":\"body_interaction\",\"action\":{JsonSerializer.Serialize(action)}}}";
		_chatSend.PutPacket(Encoding.UTF8.GetBytes(payload));
	}

	private Panel _toolConfirmPanel;
	private Label _toolConfirmBodyLabel;
	private string _pendingToolConfirmId = "";

	private void EnsureToolConfirmPanel()
	{
		if (_toolConfirmPanel != null)
			return;
		var parent = GetNode<Control>("CanvasLayer/Control");
		_toolConfirmPanel = new Panel
		{
			Name = "AgentToolConfirmPanel",
			Visible = false,
			Size = new Vector2(420f, 188f),
			CustomMinimumSize = new Vector2(420f, 188f),
			ZIndex = 120,
			MouseFilter = Control.MouseFilterEnum.Stop,
		};
		_toolConfirmPanel.AddThemeStyleboxOverride("panel", new StyleBoxFlat
		{
			BgColor = new Color(0.08f, 0.07f, 0.13f, 0.96f),
			BorderColor = new Color(0.92f, 0.72f, 0.36f, 0.95f),
			BorderWidthLeft = 2, BorderWidthTop = 2, BorderWidthRight = 2, BorderWidthBottom = 2,
			CornerRadiusTopLeft = 14, CornerRadiusTopRight = 14,
			CornerRadiusBottomLeft = 14, CornerRadiusBottomRight = 14,
			ShadowColor = new Color(0f, 0f, 0f, 0.45f),
			ShadowSize = 12,
		});
		var vbox = new VBoxContainer();
		vbox.SetAnchorsPreset(Control.LayoutPreset.FullRect);
		vbox.OffsetLeft = 16f; vbox.OffsetTop = 14f; vbox.OffsetRight = -16f; vbox.OffsetBottom = -14f;
		vbox.AddThemeConstantOverride("separation", 10);
		_toolConfirmPanel.AddChild(vbox);

		var title = new Label
		{
			Text = "Eris xin phép chạy công cụ",
			Modulate = new Color(0.96f, 0.78f, 0.40f),
		};
		title.AddThemeFontSizeOverride("font_size", 16);
		vbox.AddChild(title);

		_toolConfirmBodyLabel = new Label
		{
			AutowrapMode = TextServer.AutowrapMode.WordSmart,
			SizeFlagsVertical = Control.SizeFlags.ExpandFill,
			Modulate = new Color(0.94f, 0.92f, 0.96f),
		};
		_toolConfirmBodyLabel.AddThemeFontSizeOverride("font_size", 13);
		vbox.AddChild(_toolConfirmBodyLabel);

		var row = new HBoxContainer();
		row.AddThemeConstantOverride("separation", 10);
		row.Alignment = BoxContainer.AlignmentMode.End;
		vbox.AddChild(row);

		var denyBtn = new Button { Text = "Từ chối", CustomMinimumSize = new Vector2(105f, 34f) };
		denyBtn.Pressed += () => SendAgentToolConfirmResponse(false);
		row.AddChild(denyBtn);

		var allowBtn = new Button { Text = "Cho phép", CustomMinimumSize = new Vector2(115f, 34f) };
		allowBtn.Pressed += () => SendAgentToolConfirmResponse(true);
		row.AddChild(allowBtn);

		parent.AddChild(_toolConfirmPanel);
	}

	private void SendAgentToolConfirmResponse(bool approved)
	{
		if (_toolConfirmPanel != null)
			_toolConfirmPanel.Visible = false;
		if (string.IsNullOrWhiteSpace(_pendingToolConfirmId))
			return;
		string rid = _pendingToolConfirmId;
		_pendingToolConfirmId = "";
		string payload = $"{{\"type\":\"agent_tool_confirm_response\",\"request_id\":{JsonSerializer.Serialize(rid)},\"approved\":{(approved ? "true" : "false")}}}";
		_chatSend.PutPacket(Encoding.UTF8.GetBytes(payload));
	}

	private bool TryHandleAgentToolConfirm(string raw)
	{
		if (string.IsNullOrWhiteSpace(raw) || !raw.Contains("agent_tool_confirm_request", StringComparison.Ordinal))
			return false;
		try
		{
			using JsonDocument doc = JsonDocument.Parse(raw);
			JsonElement root = doc.RootElement;
			if (root.ValueKind != JsonValueKind.Object
				|| !root.TryGetProperty("type", out JsonElement typeNode)
				|| !string.Equals(typeNode.GetString(), "agent_tool_confirm_request", StringComparison.Ordinal))
				return false;

			string rid = root.TryGetProperty("request_id", out JsonElement rNode) ? (rNode.GetString() ?? "") : "";
			string tool = root.TryGetProperty("tool", out JsonElement tNode) ? (tNode.GetString() ?? "") : "";
			string preview = root.TryGetProperty("preview", out JsonElement pNode) ? (pNode.GetString() ?? "") : "";
			if (string.IsNullOrWhiteSpace(rid))
				return true;

			EnsureToolConfirmPanel();
			_pendingToolConfirmId = rid;
			_toolConfirmBodyLabel.Text = $"Công cụ: {tool}\nTham số: {preview}";
			Vector2 vp = GetViewportRect().Size;
			_toolConfirmPanel.Position = new Vector2(
				Mathf.Max(20f, (vp.X - _toolConfirmPanel.Size.X) * 0.5f),
				Mathf.Max(20f, (vp.Y - _toolConfirmPanel.Size.Y) * 0.42f)
			);
			_toolConfirmPanel.Visible = true;
			return true;
		}
		catch
		{
			return false;
		}
	}

	private void ApplyTypewriterEffect(string text){
		text ??= "";

		// Câu rỗng = không có gì để đọc → ẩn bong bóng luôn.
		if (string.IsNullOrWhiteSpace(text))
		{
			if (_textTween != null && _textTween.IsValid())
			{
				_textTween.Kill();
			}
			if (_sentenceHighlightTween != null && _sentenceHighlightTween.IsValid())
			{
				_sentenceHighlightTween.Kill();
			}
			HideAllSpeechBubbles();
			_bubbleHideAtMs = 0;
			_speechIsLong = false;
			_speechIsBeingRead = false;
			_currentSpeechSentenceIndex = -1;
			_speechSentences.Clear();
			_lastSpeechBubbleText = "";
			_lastSpeechBubbleTextAtMs = 0;
			if (_label != null)
				_label.Text = "";
			if (_live2DSpeechLabel != null)
				_live2DSpeechLabel.Text = "";
			if (_live2DSpeechStatus != null)
				_live2DSpeechStatus.Text = "";
			return;
		}

		string normalizedText = text.Trim();
		ulong nowMs = Time.GetTicksMsec();
		Control existingBubble = ActiveSpeechBubble();
		if (existingBubble != null
			&& existingBubble.Visible
			&& string.Equals(normalizedText, _lastSpeechBubbleText, StringComparison.Ordinal)
			&& _lastSpeechBubbleTextAtMs > 0
			&& nowMs - _lastSpeechBubbleTextAtMs < 15000)
		{
			return;
		}
		_lastSpeechBubbleText = normalizedText;
		_lastSpeechBubbleTextAtMs = nowMs;
		_speechSentences = SplitSpeechSentences(normalizedText);
		_speechIsLong = normalizedText.Length > LongSpeechImmediateChars || _speechSentences.Count > 1;
		// The Live2D bubble is a short preview; full text remains in conversation history.
		// Keep legacy 2D's manual-read behavior unchanged.
		_speechIsBeingRead = _speechIsLong && !_isLive2DMode;

		if (_textTween != null && _textTween.IsValid())
		{
			_textTween.Kill();
		}
		if (_sentenceHighlightTween != null && _sentenceHighlightTween.IsValid())
		{
			_sentenceHighlightTween.Kill();
		}

		RecordConversationAssistantMessage(text);
		SyncSpeechBubbleMode();
		if (_isLive2DMode)
		{
			BuildLive2DSpeechBubble();
			ConfigureLive2DSpeechBubbleVisual();
			EnsureControlOnCanvasLayer(_live2DSpeechBubble, 999);
			ApplyLive2DBubbleVisualState();
		}
		else
		{
			PromoteLegacySpeechBubbleToUiOverlay();
			EnsureControlOnCanvasLayer(_bubble, 999);
			ConfigureLegacySpeechBubbleVisual();
			SyncLegacySpeechBubbleOverlayTransform();
			ClampBubbleToScreen();
		}

		Control activeBubble = ActiveSpeechBubble();
		RichTextLabel activeLabel = ActiveSpeechLabel();
		Label activeStatus = ActiveSpeechStatusLabel();
		if (activeBubble == null || activeLabel == null)
			return;

		activeLabel.ClipContents = true;
		activeLabel.ScrollActive = !_isLive2DMode;
		activeLabel.ScrollFollowing = false;
		activeLabel.VisibleCharacters = -1;
		activeLabel.Text = "";
		if (activeStatus != null)
			activeStatus.Text = _ttsAudioIsPlaying ? "đang nói…" : "trò chuyện";

		bool bubbleWasVisible = activeBubble.Visible;
		activeBubble.Visible = true;
		if (_isLive2DMode && !bubbleWasVisible)
			AnimateCompanionBubbleEntrance();
		if (_isLive2DMode)
			ApplyLive2DBubbleVisualState();
		else
			SyncLegacySpeechBubbleOverlayTransform();
		ScheduleTransientOverlayRefresh();

		// Legacy 2D keeps the complete, scrollable text. The Live2D companion
		// shows a compact preview while the full utterance stays in history.
		// Sentence tracking follows TTS without dimming the companion's text.
		if (_speechIsLong)
		{
			if (_speechSentences.Count > 1)
			{
				if (_ttsAudioIsPlaying)
				{
					StartSentenceHighlightTracking(_lastTtsAudioDurationMs);
				}
				else
				{
					ApplySentenceHighlightToLabels(0, preserveScroll: false);
					if (activeStatus != null)
						activeStatus.Text = _ttsAudioIsPlaying ? "đang nói…" : "trò chuyện";
				}
			}
			else
			{
				SetSpeechLabelText(_label, EscapeBbcode(normalizedText));
				SetLive2DSpeechPreview(normalizedText);
				if (activeStatus != null)
					activeStatus.Text = _ttsAudioIsPlaying ? "đang nói…" : "trò chuyện";
			}
			ResetSpeechScrollToTop(_label);
			ResetSpeechScrollToTop(_live2DSpeechLabel);
			if (_isLive2DMode)
				ScheduleCompanionBubbleAutoHide();
			else
				_bubbleHideAtMs = 0;
			return;
		}

		// Với lời ngắn (1 câu): vẫn giữ hiệu ứng gõ nhẹ. Không auto-follow xuống cuối.
		_textTween = CreateTween();
		float totalDuration = Mathf.Max(0.01f, normalizedText.Length * 0.05f);
		if (BubbleReadSeconds > 0f)
		{
			float readSeconds = Mathf.Max(BubbleReadSeconds, normalizedText.Length * 0.06f);
			_bubbleHideAtMs = Time.GetTicksMsec() + (ulong)((totalDuration + readSeconds) * 1000f);
		}
		else
		{
			_bubbleHideAtMs = 0;
		}
		_textTween.TweenMethod(
			Callable.From<int>(count => RevealTypewriterText(normalizedText, count)),
			0, normalizedText.Length, totalDuration);
	}

	private void RevealTypewriterText(string fullText, int count)
	{
		fullText ??= "";
		count = Mathf.Clamp(count, 0, fullText.Length);
		string partial = fullText.Substring(0, count);

		// Đồng bộ cả hai presenter. Nếu người dùng đổi 2D/Live2D từ context menu
		// giữa lúc đang gõ, tween không tiếp tục viết vào bubble đã bị ẩn.
		string escaped = EscapeBbcode(partial);
		SetSpeechLabelText(_label, escaped);
		SetLive2DSpeechPreview(partial);
	}

	private static void SetSpeechLabelText(RichTextLabel target, string text, bool preserveScroll = false)
	{
		if (target == null)
			return;
		var vscroll = preserveScroll ? target.GetVScrollBar() : null;
		double prevScroll = vscroll?.Value ?? 0;
		target.Text = text ?? "";
		if (preserveScroll && vscroll != null && prevScroll > 0)
		{
			vscroll.CallDeferred("set_value", prevScroll);
		}
	}

	private static void ResetSpeechScrollToTop(RichTextLabel target)
	{
		if (target == null)
			return;
		// Deferred sau layout: scrollbar thường chưa tính xong ở frame set Text.
		target.CallDeferred("scroll_to_line", 0);
	}

	private static List<string> SplitSpeechSentences(string text)
	{
		var list = new List<string>();
		if (string.IsNullOrWhiteSpace(text))
			return list;

		string[] rawParts = SentenceSplitterRegex.Split(text.Trim());
		foreach (string part in rawParts)
		{
			string trimmed = part.Trim();
			if (!string.IsNullOrEmpty(trimmed))
				list.Add(trimmed);
		}
		return list;
	}

	private string RenderSpeechSentencesBbcode(int activeIndex, bool darkBackground)
	{
		if (_speechSentences == null || _speechSentences.Count == 0)
			return EscapeBbcode(_lastSpeechBubbleText);

		if (activeIndex < 0 || activeIndex >= _speechSentences.Count)
		{
			var sbClean = new StringBuilder();
			for (int i = 0; i < _speechSentences.Count; i++)
			{
				sbClean.Append(EscapeBbcode(_speechSentences[i]));
				if (i < _speechSentences.Count - 1)
					sbClean.Append(" ");
			}
			return sbClean.ToString();
		}

		string activeColorHex = darkBackground ? "#ffffff" : "#1a121f";
		string dimmedColorHex = darkBackground ? "#7c8b82" : "#8a7e8a";

		var sb = new StringBuilder();
		for (int i = 0; i < _speechSentences.Count; i++)
		{
			string escaped = EscapeBbcode(_speechSentences[i]);
			if (i == activeIndex)
			{
				sb.Append($"[b][color={activeColorHex}]{escaped}[/color][/b]");
			}
			else
			{
				sb.Append($"[color={dimmedColorHex}]{escaped}[/color]");
			}
			if (i < _speechSentences.Count - 1)
			{
				sb.Append(" ");
			}
		}
		return sb.ToString();
	}

	private void ApplySentenceHighlightToLabels(int activeIndex, bool preserveScroll = false)
	{
		if (_label != null)
			SetSpeechLabelText(_label, RenderSpeechSentencesBbcode(activeIndex, darkBackground: false), preserveScroll);
		// Never dim unread/read sentences on the companion bubble.
		// When speech is long, follow the speaking sentence instead of scrolling a text box.
		SetLive2DSpeechPreview(_lastSpeechBubbleText, activeIndex);
	}

	private void StartSentenceHighlightTracking(float durationMs)
	{
		if (_sentenceHighlightTween != null && _sentenceHighlightTween.IsValid())
		{
			_sentenceHighlightTween.Kill();
			_sentenceHighlightTween = null;
		}

		if (_speechSentences == null || _speechSentences.Count <= 1)
			return;

		if (durationMs <= 0f)
		{
			durationMs = Math.Max(3000f, _lastSpeechBubbleText.Length * 65f);
		}

		int count = _speechSentences.Count;
		int totalChars = 0;
		for (int i = 0; i < count; i++)
			totalChars += Math.Max(1, _speechSentences[i].Length);

		float[] startTimes = new float[count];
		startTimes[0] = 0f;
		for (int i = 1; i < count; i++)
		{
			float prevShare = Math.Max(1, _speechSentences[i - 1].Length) / (float)totalChars;
			startTimes[i] = startTimes[i - 1] + durationMs * prevShare;
		}

		_currentSpeechSentenceIndex = 0;
		ApplySentenceHighlightToLabels(0, preserveScroll: false);
		if (ActiveSpeechStatusLabel() is { } status)
			status.Text = _ttsAudioIsPlaying ? "đang nói…" : "trò chuyện";

		float durationSec = durationMs / 1000f;
		_sentenceHighlightTween = CreateTween();
		_sentenceHighlightTween.TweenMethod(
			Callable.From<float>(currentMs =>
			{
				int activeIdx = 0;
				for (int i = count - 1; i >= 0; i--)
				{
					if (currentMs >= startTimes[i])
					{
						activeIdx = i;
						break;
					}
				}
				if (activeIdx != _currentSpeechSentenceIndex)
				{
					_currentSpeechSentenceIndex = activeIdx;
					ApplySentenceHighlightToLabels(activeIdx, preserveScroll: true);
					if (ActiveSpeechStatusLabel() is { } st)
						st.Text = _ttsAudioIsPlaying ? "đang nói…" : "trò chuyện";
				}
			}),
			0f, durationMs, durationSec
		);
		_sentenceHighlightTween.Finished += () =>
		{
			CompleteSentenceHighlight();
		};
	}

	private void CompleteSentenceHighlight()
	{
		if (_sentenceHighlightTween != null && _sentenceHighlightTween.IsValid())
		{
			_sentenceHighlightTween.Kill();
			_sentenceHighlightTween = null;
		}
		_currentSpeechSentenceIndex = -1;
		if (_speechSentences != null && _speechSentences.Count > 1)
		{
			ApplySentenceHighlightToLabels(-1, preserveScroll: true);
		}
		if (ActiveSpeechStatusLabel() is { } status)
			status.Text = _ttsAudioIsPlaying ? "đang nói…" : "vừa nói";
		if (_isLive2DMode)
		{
			SetLive2DSpeechPreview(_lastSpeechBubbleText);
			ScheduleCompanionBubbleAutoHide();
		}
	}

	private void DismissSpeechBubble()
	{
		if (_textTween != null && _textTween.IsValid())
			_textTween.Kill();
		if (_sentenceHighlightTween != null && _sentenceHighlightTween.IsValid())
			_sentenceHighlightTween.Kill();
		HideAllSpeechBubbles();
		_bubbleHideAtMs = 0;
		_speechIsBeingRead = false;
		_speechIsLong = false;
		_currentSpeechSentenceIndex = -1;
		_speechSentences.Clear();
		_lastSpeechBubbleText = "";
		UpdateMousePassthrough();
	}

	private void UpdateAnimation()
	{
		// Climb phases
		if (_climbPhase == ClimbPhase.GoingToWall)
		{
			if (_avatar.Animation != "stand_walk") _avatar.Play("stand_walk");
			float scaleX = _climbUpWallX > _body.Position.X ? -1f : 1f;
			_avatar.Scale = new Vector2(scaleX * _characterScale, _characterScale);
			_bubble.Scale = new Vector2(scaleX, 1f);
			_bubble.Position = new Vector2(_bubbleBasePos.X * scaleX * _characterScale, _bubbleBasePos.Y * _characterScale);
			return;
		}
		if (_climbPhase == ClimbPhase.Up || _climbPhase == ClimbPhase.Down)
		{
			if (_avatar.Animation != "climb") _avatar.Play("climb");
			float wallX = _climbPhase == ClimbPhase.Up ? _climbUpWallX : _climbDownWallX;
			float scaleX = wallX < GetViewportRect().Size.X / 2f ? 1f : -1f;
			_avatar.Scale = new Vector2(scaleX * _characterScale, _characterScale);
			_bubble.Scale = new Vector2(scaleX, 1f);
			_bubble.Position = new Vector2(_bubbleBasePos.X * scaleX * _characterScale, _bubbleBasePos.Y * _characterScale);
			return;
		}
		if (_climbPhase == ClimbPhase.Top || _climbPhase == ClimbPhase.TopHold)
		{
			if (_avatar.Animation != "climb_top") _avatar.Play("climb_top");
			ApplyFacingForTopClimb();
			return;
		}

		// Normal
		if (_isFalling)
		{
			if (_avatar.Animation != "air")
			{
				_avatar.Play("air");
				GD.Print("[Anim] Chuyển sang animation: air (rơi tự do)");
			}
		}
		else
		{
			if (_avatar.Animation != _currentAction)
				_avatar.Play(_currentAction);
			if (_isWalking)
			{
				ApplyHorizontalFacing(_moveDir >= 0f ? 1 : -1);
			}
			else
			{
				ApplyFacingForCurrentAction();
			}
		}
	}

	private void ApplyHorizontalFacing(int facingDir)
	{
		_facingDir = facingDir >= 0 ? 1 : -1;
		float flipX = _facingDir == 1 ? -1f : 1f;
		_avatar.Scale = new Vector2(flipX * _characterScale, _characterScale);
		_bubble.Scale = new Vector2(flipX, 1f);
		_bubble.Position = new Vector2(_bubbleBasePos.X * flipX * _characterScale, _bubbleBasePos.Y * _characterScale);
	}

	private void ApplyFacingForCurrentAction()
	{
		if (_currentAction == "air_swing_l")
		{
			ApplyHorizontalFacing(-1);
			return;
		}

		if (_currentAction == "air_swing_r")
		{
			ApplyHorizontalFacing(1);
			return;
		}

		ApplyHorizontalFacing(_facingDir);
	}

	private void ApplyFacingForTopClimb()
	{
		int topFacing = _facingDir;
		if (_climbPhase == ClimbPhase.Top)
		{
			float topTargetX = float.IsNaN(_climbTopTargetX) ? _climbDownWallX : _climbTopTargetX;
			topFacing = topTargetX >= _body.Position.X ? 1 : -1;
		}
		else if (_climbPhase == ClimbPhase.TopHold)
		{
			if (Mathf.IsEqualApprox(_body.Position.X, _spriteHalfSize.X))
				topFacing = 1;
			else if (Mathf.IsEqualApprox(_body.Position.X, GetViewportRect().Size.X - _spriteHalfSize.X))
				topFacing = -1;
		}

		ApplyHorizontalFacing(topFacing);
	}

	private void ClampBubbleToScreen()
	{
		Control bubble = ActiveSpeechBubble();
		if (bubble == null)
			return;
		Vector2 screenSize = GetViewportRect().Size;
		Vector2 bubbleGlobal = bubble.GlobalPosition;
		float bubbleW = bubble.Size.X;
		if (bubbleW <= 0f) return;

		float clampedX = Mathf.Clamp(bubbleGlobal.X, 0f, screenSize.X - bubbleW);
		if (!Mathf.IsEqualApprox(clampedX, bubbleGlobal.X))
			bubble.GlobalPosition = new Vector2(clampedX, bubbleGlobal.Y);
	}

	private void ScheduleBodyTimeline(BodyTimeline timeline)
	{
		if (timeline == null || !timeline.HasEvents || _motion == null)
			return;

		_bodyTimelineQueue.Clear();
		foreach (var item in timeline.Events)
		{
			if (item == null)
				continue;
			_bodyTimelineQueue.Add(new ScheduledBodyTimelineEvent { Event = item });
		}

		_bodyTimelineQueue.Sort((a, b) => a.Event.AtMs.CompareTo(b.Event.AtMs));
		_bodyTimelineStartedAtMs = Time.GetTicksMsec();
		int durationMs = Math.Max(timeline.DurationMs, 250);
		foreach (var item in _bodyTimelineQueue)
			durationMs = Math.Max(durationMs, item.Event.AtMs + Math.Max(120, item.Event.DurationMs));

		// Khi stage đang diễn một act ngắn, tắt idle tự động một nhịp để pose không
		// bị đè bởi autonomy local.  Đây chỉ là cửa sổ mềm; drag/user motion vẫn chạy.
		_bodyTimelineActiveUntilMs = _bodyTimelineStartedAtMs + (ulong)Math.Min(durationMs + 350, 30000);
		_bodyTimelineTurnId = timeline.TurnId ?? "";
		_lastRemoteMotionAt = GetRuntimeSeconds();
	}

	private void UpdateBodyTimeline()
	{
		if (_bodyTimelineQueue.Count == 0)
		{
			if (Time.GetTicksMsec() > _bodyTimelineActiveUntilMs)
				_bodyTimelineTurnId = "";
			return;
		}

		ulong now = Time.GetTicksMsec();
		ulong elapsed = now >= _bodyTimelineStartedAtMs ? now - _bodyTimelineStartedAtMs : 0;
		bool allApplied = true;
		foreach (var item in _bodyTimelineQueue)
		{
			if (item.Applied)
				continue;
			allApplied = false;
			if (elapsed < (ulong)Math.Max(0, item.Event.AtMs))
				continue;

			ApplyBodyTimelineEvent(item.Event);
			item.Applied = true;
		}

		if (allApplied || _bodyTimelineQueue.TrueForAll(item => item.Applied))
			_bodyTimelineQueue.Clear();
	}

	private bool HasActiveBodyTimeline()
	{
		return Time.GetTicksMsec() <= _bodyTimelineActiveUntilMs;
	}

	private void ApplyBodyTimelineEvent(BodyTimelineEvent item)
	{
		if (item == null || _motion == null)
			return;
		if (!string.Equals(item.Kind, "motion", StringComparison.OrdinalIgnoreCase))
			return;

		_motion.ApplyCommand(
			new MotionCommand(
				intent: item.Intent,
				poseAnimation: item.Name,
				nextAnimation: "",
				bounceAction: "",
				facingDir: item.Facing,
				targetX: item.TargetX),
			_body.Position,
			GetViewportRect().Size);
	}

	private void UpdateLocalBodyAutonomy(float delta)
	{
		if (!EnableAutonomousIdleMovement || _bodyAutonomy == null || _motion == null)
			return;
		if (HasActiveBodyTimeline())
			return;

		_bodyAutonomy.TickMinSeconds = AutonomousIdleMoveMinSeconds;
		_bodyAutonomy.TickMaxSeconds = AutonomousIdleMoveMaxSeconds;
		_bodyAutonomy.EnableDebugLog = EnableBodyAutonomyDebugLog;

		var context = new BodyAutonomyContext(
			bodyPosition: _body.Position,
			screenSize: GetViewportRect().Size,
			currentAction: _motion.CurrentAction,
			motionBusy: _motion.IsBusy,
			chatVisible: _chatPanel != null && _chatPanel.Visible,
			isTopPerched: _motion.IsTopPerched);

		if (!_bodyAutonomy.TryUpdate(delta, context, out var decision))
			return;

		_motion.ApplyCommand(decision.Command, _body.Position, GetViewportRect().Size);
		if (!string.IsNullOrWhiteSpace(decision.OptionalSpeech))
			ApplyTypewriterEffect(decision.OptionalSpeech);
	}

	private void UpdateAutonomousIdleMovement(float delta)
	{
		if (!EnableAutonomousIdleMovement || _motion == null)
			return;
		if (_motion.IsBusy || _motion.CurrentAction != "stand")
			return;
		if (_chatPanel != null && _chatPanel.Visible)
			return;
		if (GetRuntimeSeconds() - _lastRemoteMotionAt < Math.Max(0.5f, AutonomousIdleRemoteCooldownSeconds))
			return;

		_autonomousMoveCooldown -= delta;
		if (_autonomousMoveCooldown > 0f)
			return;

		float roll = (float)_rng.NextDouble();
		if (roll <= Mathf.Clamp(AutonomousIdleWalkChance, 0f, 1f))
		{
			float target = 0.12f + (float)_rng.NextDouble() * 0.76f;
			int facing = target >= (_body.Position.X / Math.Max(1f, GetViewportRect().Size.X)) ? 1 : -1;
			_motion.ApplyCommand(
				new MotionCommand(
					intent: "walk_to",
					poseAnimation: "stand_walk",
					nextAnimation: "stand",
					bounceAction: "",
					facingDir: facing,
					targetX: target),
				_body.Position,
				GetViewportRect().Size);
		}
		else if (roll <= Mathf.Clamp(AutonomousIdleWalkChance + AutonomousIdleFaceChance, 0f, 1f))
		{
			int facing = _rng.NextDouble() >= 0.5 ? 1 : -1;
			_motion.ApplyCommand(
				new MotionCommand(
					intent: "face",
					poseAnimation: "stand",
					nextAnimation: "",
					bounceAction: "",
					facingDir: facing,
					targetX: -1f),
				_body.Position,
				GetViewportRect().Size);
		}

		ResetAutonomousIdleMovementCooldown();
	}

	private void ResetAutonomousIdleMovementCooldown()
	{
		float min = Math.Max(1f, AutonomousIdleMoveMinSeconds);
		float max = Math.Max(min, AutonomousIdleMoveMaxSeconds);
		_autonomousMoveCooldown = (float)(min + _rng.NextDouble() * (max - min));
	}

	private static bool HasRemoteMotionCommand(string motionIntent, string animation, string nextAnimation, int motionFacing, float motionTargetX)
	{
		if (!string.IsNullOrWhiteSpace(motionIntent))
			return true;
		if (motionFacing != 0)
			return true;
		if (motionTargetX >= 0f)
			return true;
		if (!string.IsNullOrWhiteSpace(nextAnimation))
			return true;
		return !string.Equals(animation, "stand", StringComparison.Ordinal);
	}

	private static double GetRuntimeSeconds()
	{
		return Time.GetTicksMsec() / 1000.0;
	}

	private string NormalizeAnimationName(string animation, int facingDir, bool allowEmpty = false)
	{
		string value = (animation ?? "").Trim();
		if (string.IsNullOrEmpty(value))
			return allowEmpty ? "" : "stand";

		if (_animAliases.TryGetValue(value, out var mapped))
		{
			GD.Print($"[Anim] Alias '{value}' -> '{mapped}'");
			value = mapped;
		}

		if (_validAnimations.Contains(value))
			return value;

		string fallback = (facingDir == 1 || facingDir == -1) ? "stand_walk" : "stand";
		GD.PrintErr($"[Anim] Animation không hợp lệ: '{value}', fallback về '{fallback}'.");
		return allowEmpty ? "" : fallback;
	}

	private static string InferMotionIntent(string animation, string nextAnimation, int facingDir, float targetX)
	{
		if (animation == "climb" && nextAnimation == "climb_top")
			return "climb_to_top";
		if (animation == "climb_top")
			return "climb_to_top";
		if (animation == "climb")
			return "climb_loop";
		if (animation == "air_swing_l" || animation == "air_swing_r")
			return "drop";
		if (targetX >= 0f)
			return "walk_to";
		if (animation == "stand_walk")
			return "walk";
		if (facingDir == 1 || facingDir == -1)
			return "face";
		return "";
	}

	private void ParseAndApply(string raw)
	{
		TryCaptureRuntimePresence(raw);
		if (TryHandleAgentToolConfirm(raw))
			return;
		if (TryHandleTtsEvent(raw))
			return;
		if (TryHandleWorkspaceLivePacket(raw))
			return;
		if (TryHandleWorkspaceDocumentPacket(raw))
			return;
		if (TryHandleWorkspaceArtifactPacket(raw))
			return;
		if (TryHandleAutonomyGoalsPacket(raw))
			return;
		if (TryHandleMemoryPanelPacket(raw))
			return;
		var payload = _decisionParser.Parse(raw);
		if (payload.HasEmotionDebug)
		{
			_latestEmotionDebug = MergeRuntimePresence(payload.EmotionDebug);
		}
		if (payload.HasPrivateMindDebug && !string.IsNullOrWhiteSpace(payload.PrivateMindDebugJson))
		{
			_latestPrivateMindDebugJson = payload.PrivateMindDebugJson;
			SavePrivateMindState();
		}
		TryCaptureIdentityRuntimeBlock(raw);
		TryCaptureAndAcknowledgePanelState(raw);
		TryApplySettingsUpdateAck(raw);

		// eris.stage là control envelope đối với text, nhưng body_timeline trong đó
		// vẫn là lệnh sân khấu thật. Thi hành body directive trước khi return; nếu
		// không, Live2D biết Eris đang nghĩ còn body 2D đứng như tượng vì parser đã
		// đọc đúng timeline rồi tự vứt nó ở cửa kiểm soát.
		if (payload.HasBodyBias)
			_bodyAutonomy?.ApplyCognitionBias(payload.BodyBias);
		if (payload.HasRemoteMotion || payload.HasBodyTimeline)
			_lastRemoteMotionAt = GetRuntimeSeconds();
		if (payload.HasBodyTimeline)
			ScheduleBodyTimeline(payload.BodyTimeline);
		else if (payload.HasExplicitMotion)
			_motion.ApplyCommand(payload.MotionCommand, _body.Position, GetViewportRect().Size);

		// eris.stage chỉ mang lifecycle/choreography. Bubble public chỉ được nhả
		// bởi body payload chuẩn tại audio_start/timeout/failure; không để stage
		// event (có cả tts_text Nhật) chen vào và tạo text thứ hai.
		if (payload.IsControlEnvelope)
			return;

		if (!string.IsNullOrEmpty(payload.ParseMode) || !string.IsNullOrEmpty(payload.DebugTrace) || !string.IsNullOrEmpty(payload.ParserTrace))
		{
			GD.Print($"[AI Debug] parse_mode={payload.ParseMode}");
			if (!string.IsNullOrEmpty(payload.DebugTrace))
				GD.Print($"[AI Debug] trace={payload.DebugTrace}");
			if (!string.IsNullOrEmpty(payload.ParserTrace))
				GD.Print($"[AI Debug] parser={payload.ParserTrace}");
		}

		if ((payload.HasTextField || !payload.ParsedJson) && !string.IsNullOrWhiteSpace(payload.Text))
		{
			// Liên kết nội dung panel theo turn_id có sẵn trên stage packet.
			// Không thay đổi text, hash hay cấu trúc public sealed datagram.
			_conversationIncomingTurnId = ExtractConversationTurnId(raw);
			try { ApplyTypewriterEffect(payload.Text); }
			finally { _conversationIncomingTurnId = ""; }
		}
	}


	private bool TryHandleTtsEvent(string raw)
	{
		if (string.IsNullOrWhiteSpace(raw))
			return false;
		try
		{
			using JsonDocument doc = JsonDocument.Parse(raw);
			JsonElement root = doc.RootElement;
			if (root.ValueKind != JsonValueKind.Object
				|| !root.TryGetProperty("type", out JsonElement typeNode)
				|| typeNode.ValueKind != JsonValueKind.String
				|| !string.Equals(typeNode.GetString(), "tts_event", StringComparison.Ordinal))
				return false;

			string eventType = root.TryGetProperty("event_type", out JsonElement eventNode)
				&& eventNode.ValueKind == JsonValueKind.String
				? (eventNode.GetString() ?? "").Trim().ToLowerInvariant()
				: "";
			string turnId = root.TryGetProperty("turn_id", out JsonElement turnNode)
				&& turnNode.ValueKind == JsonValueKind.String
				? turnNode.GetString() ?? ""
				: "";
			int segmentId = ReadTtsInt(root, "segment_id", 0);
			int segmentCount = ReadTtsSegmentCount(root, segmentId);

			if (eventType == "audio_start")
			{
				bool newAudioTurn = !string.Equals(_ttsBodyAudioTurnId, turnId, StringComparison.Ordinal);
				_ttsAudioIsPlaying = true;
				_ttsBodyAudioTurnId = turnId;
				_ttsBodyAudioSegmentCount = Math.Max(segmentCount, segmentId + 1);

				float durationMs = 0f;
				if (root.TryGetProperty("audio_duration_ms", out JsonElement durNode) && durNode.TryGetSingle(out float parsedDur))
				{
					durationMs = parsedDur;
				}
				_lastTtsAudioDurationMs = durationMs;

				if (newAudioTurn && _speechSentences != null && _speechSentences.Count > 1)
					StartSentenceHighlightTracking(durationMs);
				if (ActiveSpeechStatusLabel() is { } status)
					status.Text = "đang nói…";
				return true;
			}

			if (eventType is "audio_done" or "audio_playback_done")
			{
				if (string.IsNullOrWhiteSpace(_ttsBodyAudioTurnId)
					|| string.IsNullOrWhiteSpace(turnId)
					|| string.Equals(turnId, _ttsBodyAudioTurnId, StringComparison.Ordinal))
				{
					int totalSegments = Math.Max(_ttsBodyAudioSegmentCount, segmentCount);
					if (segmentId >= totalSegments - 1 || eventType == "audio_playback_done")
					{
						_ttsAudioIsPlaying = false;
						ClearTtsBodyAudioMute();
						CompleteSentenceHighlight();
					}
				}
				return true;
			}

			if (eventType == "audio_failed" || eventType == "audio_cancelled")
			{
				// An outdated TTS event must not change the new turn's visible bubble.
				if (!string.IsNullOrWhiteSpace(turnId) && !string.IsNullOrWhiteSpace(_ttsBodyAudioTurnId)
					&& !string.Equals(turnId, _ttsBodyAudioTurnId, StringComparison.Ordinal))
					return true;
				_ttsAudioIsPlaying = false;
				ClearTtsBodyAudioMute();
				CompleteSentenceHighlight();
				if (ActiveSpeechStatusLabel() is { } status)
					status.Text = "giọng bị ngắt";
				return true;
			}

			return true;
		}
		catch (JsonException)
		{
			return false;
		}
	}

	private void ClearTtsBodyAudioMute()
	{
		_ttsBodyAudioTurnId = "";
		_ttsBodyAudioSegmentCount = 1;
	}

	private static int ReadTtsSegmentCount(JsonElement root, int segmentId)
	{
		int explicitCount = ReadTtsInt(root, "segment_count", 0);
		if (explicitCount > 0)
			return explicitCount;
		if (root.TryGetProperty("turn_segments", out JsonElement segments) && segments.ValueKind == JsonValueKind.Array)
			return Math.Max(segments.GetArrayLength(), segmentId + 1);
		return Math.Max(1, segmentId + 1);
	}

	private static int ReadTtsInt(JsonElement root, string key, int fallback)
	{
		if (root.ValueKind != JsonValueKind.Object || !root.TryGetProperty(key, out JsonElement value))
			return fallback;
		if (value.ValueKind == JsonValueKind.Number && value.TryGetInt32(out int number))
			return number;
		if (value.ValueKind == JsonValueKind.String && int.TryParse(value.GetString(), out int parsed))
			return parsed;
		return fallback;
	}

	private void TryCaptureAndAcknowledgePanelState(string raw)
	{
		if (string.IsNullOrWhiteSpace(raw))
			return;
		try
		{
			using JsonDocument doc = JsonDocument.Parse(raw);
			JsonElement root = doc.RootElement;
			if (root.ValueKind != JsonValueKind.Object
				|| !root.TryGetProperty("type", out JsonElement typeNode)
				|| !string.Equals(typeNode.GetString(), "panel_state_update", StringComparison.Ordinal))
				return;

			string packetId = root.TryGetProperty("packet_id", out JsonElement packetNode)
				? packetNode.GetString() ?? ""
				: "";
			if (!string.IsNullOrWhiteSpace(packetId)
				&& string.Equals(packetId, _lastPanelPacketId, StringComparison.Ordinal))
				return;

			bool hasPrivateMind = root.TryGetProperty("private_mind_digest", out JsonElement privateMind)
				&& JsonObjectHasContent(privateMind);
			bool hasEmotion = root.TryGetProperty("emotion_debug", out JsonElement emotion)
				&& JsonObjectHasContent(emotion);
			bool hasLegacyDepth = root.TryGetProperty("depth_v2", out JsonElement depth)
				&& JsonObjectHasContent(depth);
			bool hasIdentity = root.TryGetProperty("identity_runtime", out JsonElement identityRuntime)
				&& JsonObjectHasContent(identityRuntime);
			// identity_runtime là contract chính; depth_v2 chỉ còn compatibility alias.
			bool hasDepth = hasIdentity || hasLegacyDepth;
			bool complete = hasIdentity && (hasEmotion || hasPrivateMind);

			if (root.TryGetProperty("hardening_status", out JsonElement hardening)
				&& hardening.ValueKind == JsonValueKind.Object)
			{
				_latestHardeningStatusJson = hardening.GetRawText();
			}

			double sentAt = 0.0;
			if (root.TryGetProperty("sent_at", out JsonElement sentAtNode)
				&& sentAtNode.ValueKind == JsonValueKind.Number)
				sentAtNode.TryGetDouble(out sentAt);

			var ack = new Dictionary<string, object>
			{
				["type"] = "panel_state_ack",
				["packet_id"] = packetId,
				["sent_at"] = sentAt,
				["received_at_ms"] = Time.GetTicksMsec(),
				["has_private_mind"] = hasPrivateMind,
				["has_emotion"] = hasEmotion,
				["has_depth"] = hasDepth,
				["has_identity"] = hasIdentity,
				["complete"] = complete,
			};
			Error error = _chatSend.PutPacket(Encoding.UTF8.GetBytes(JsonSerializer.Serialize(ack)));
			if (error == Error.Ok && !string.IsNullOrWhiteSpace(packetId))
				_lastPanelPacketId = packetId;
		}
		catch (Exception ex)
		{
			GD.PrintErr($"[panel ack] parse/send failed: {ex.Message}");
		}
	}

	private static bool JsonObjectHasContent(JsonElement element)
	{
		if (element.ValueKind != JsonValueKind.Object)
			return false;
		var enumerator = element.EnumerateObject();
		return enumerator.MoveNext();
	}

	private void SavePrivateMindState()
	{
		if (string.IsNullOrWhiteSpace(_latestPrivateMindDebugJson))
			return;
		try
		{
			using var file = Godot.FileAccess.Open(PrivateMindStatePath, Godot.FileAccess.ModeFlags.Write);
			if (file != null)
				file.StoreString(_latestPrivateMindDebugJson);
		}
		catch (Exception ex)
		{
			GD.PrintErr($"[PrivateMind] Save state failed: {ex.Message}");
		}
	}

	private static string CompactText(string text, int limit)
	{
		string clean = (text ?? "").Replace("\r", " ").Replace("\n", " ").Trim();
		while (clean.Contains("  ", StringComparison.Ordinal))
			clean = clean.Replace("  ", " ", StringComparison.Ordinal);
		if (clean.Length <= limit)
			return clean;
		return clean.Substring(0, Math.Max(0, limit - 3)).TrimEnd() + "...";
	}

	private static string EscapeBbcode(string text)
	{
		return (text ?? "").Replace("[", "\\[").Replace("]", "\\]");
	}

	private void ApplyAnimationCommand(string animation, int direction, string nextAnimation)
	{
		_nextAction = nextAnimation;
		// Chuẩn hóa alias trước (walk -> stand_walk, v.v.)
		if (_animAliases.TryGetValue(animation, out var mapped))
		{
			GD.Print($"[Anim] Alias '{animation}' -> '{mapped}'");
			animation = mapped;
		}

		// Kiểm tra animation có hợp lệ không
		if (!_validAnimations.Contains(animation))
		{
			// Nếu có direction thì người dùng muốn đi, fallback về stand_walk
			string fallback = (direction == 1 || direction == -1) ? "stand_walk" : "stand";
			GD.PrintErr($"[Anim] Animation không hợp lệ: '{animation}', fallback về '{fallback}'.");
			animation = fallback;
		}
		if (direction == 1 || direction == -1)
		{
			_moveDir = direction;
			_facingDir = direction;
			GD.Print($"[Physics] Đổi hướng di chuyển thành: {direction}");
		}

		// Ngắt climb đang chạy nếu có
		if (_climbPhase != ClimbPhase.None)
		{
			_climbPhase = ClimbPhase.None;
			_climbTopTargetX = float.NaN;
			_avatar.Scale = Vector2.One;
			_bubble.Scale = Vector2.One;
			_velocityY = 0f;
			_isFalling = false;
		}

		_currentAction = animation;
		_isWalking = (animation == "stand_walk");

		if (!_isWalking)
		{
			ApplyFacingForCurrentAction();
		}

		if (animation == "climb")
		{
			StartClimb();
			return;
		}

	}

	private void StartClimb()
	{
		Vector2 screenSize = GetViewportRect().Size;
		float wallXRight = screenSize.X - _spriteHalfSize.X;
		float wallXLeft  = _spriteHalfSize.X;
		float posX = _body.Position.X;

		// Leo tường gần nhất trước
		if (wallXRight - posX <= posX - wallXLeft)
		{
			_climbUpWallX   = wallXRight;
			_climbDownWallX = wallXLeft;
		}
		else
		{
			_climbUpWallX   = wallXLeft;
			_climbDownWallX = wallXRight;
		}

		_climbTopTargetX = _nextAction == "climb_top"
			? (!float.IsNaN(_targetX) ? _targetX : _climbUpWallX)
			: float.NaN;

		_climbPhase = ClimbPhase.GoingToWall;
	}

	private void UpdateClimbMovement(ref Vector2 pos, Vector2 screenSize, float d)
	{
		float ceilingY = _spriteHalfSize.Y;
		float floorY   = screenSize.Y - _spriteHalfSize.Y;

		switch (_climbPhase)
		{
			case ClimbPhase.GoingToWall:
				float dx = _climbUpWallX - pos.X;
				pos.X += Mathf.Sign(dx) * _moveSpeed * d;
				if (Mathf.Abs(dx) < _moveSpeed * d + 2f)
				{
					pos.X = _climbUpWallX;
					_climbPhase = ClimbPhase.Up;
				}
				break;

			case ClimbPhase.Up:
				pos.X  = _climbUpWallX;
				pos.Y -= ClimbSpeed * d;
				if (pos.Y <= ceilingY)
				{
					pos.Y = ceilingY;
					_climbPhase = ClimbPhase.Top;
				}
				break;

			case ClimbPhase.Top:
				pos.Y = ceilingY;
				float topTargetX = float.IsNaN(_climbTopTargetX) ? _climbDownWallX : _climbTopTargetX;
				float dx2 = topTargetX - pos.X;
				pos.X += Mathf.Sign(dx2) * _moveSpeed * d;
				if (Mathf.Abs(dx2) < _moveSpeed * d + 2f)
				{
					pos.X = topTargetX;
					if (float.IsNaN(_climbTopTargetX))
					{
						_climbPhase = ClimbPhase.Down;
					}
					else
					{
						_climbPhase = ClimbPhase.TopHold;
						_currentAction = "climb_top";
						_nextAction = "";
						_targetX = float.NaN;
					}
				}
				break;

			case ClimbPhase.TopHold:
				pos.Y = ceilingY;
				if (!float.IsNaN(_climbTopTargetX))
					pos.X = _climbTopTargetX;
				_velocityY = 0f;
				_isFalling = false;
				break;

			case ClimbPhase.Down:
				pos.X  = _climbDownWallX;
				pos.Y += ClimbSpeed * d;
				if (pos.Y >= floorY)
				{
					pos.Y          = floorY;
					_climbPhase    = ClimbPhase.None;
					_velocityY     = 0f;
					_isFalling     = false;
					_currentAction = "stand";
					_isWalking     = false;
					_climbTopTargetX = float.NaN;
					_avatar.Scale  = new Vector2(_characterScale, _characterScale);
					_bubble.Scale  = Vector2.One;
				}
				break;
		}
	}

	private void OnBounceAnimationFinished()
	{
		_motion.NotifyAnimationFinished();
	}

	private void OnAudioFinished()
	{
	}

	private void ApplyAnimation(string animation)
	{
		GD.Print($"[Anim] Áp dụng animation: \"{animation}\"");
		if (animation == "stand_walk")
		{
			_isWalking = true;
			_avatar.Play("stand_walk");
			GD.Print("[Anim] Chế độ đi bộ BẬT.");
		}
		else
		{
			_isWalking = false;
			_avatar.Scale = new Vector2(_characterScale, _characterScale);
			_avatar.Play(animation);
			GD.Print($"[Anim] Chế độ đi bộ TẮT. Đang phát: {animation}");
		}
	}

	private void StartVisionProcess()
	{
		_processes?.StartVision(BuildServiceConfig());
	}

	private void StopVisionProcess()
	{
		_processes?.StopVision();
	}

	private void ToggleVisionProcess()
	{
		_processes?.ToggleVision(BuildServiceConfig());
	}

	private bool ShouldLogVisionOutput(string line)
	{
		if (string.IsNullOrWhiteSpace(line))
			return false;

		string trimmed = line.Trim();

		return
			trimmed.Contains("[Init]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[Shutdown]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[Loop]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[Parse]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[LLM]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[Vision]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[Chat]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[AI Decision]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[AI Tư duy]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[AI Chain of Thought]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[chat raw]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[directive raw]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[raw]", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[Lỗi", StringComparison.OrdinalIgnoreCase) ||
			trimmed.Contains("[Error]", StringComparison.OrdinalIgnoreCase);
	}

	private bool ShouldLogVisionStderr(string line)
	{
		if (string.IsNullOrWhiteSpace(line))
			return false;

		return
			line.Contains("Traceback", StringComparison.OrdinalIgnoreCase) ||
			line.Contains("Exception", StringComparison.OrdinalIgnoreCase) ||
			line.Contains("error loading model", StringComparison.OrdinalIgnoreCase) ||
			line.Contains("failed to load model", StringComparison.OrdinalIgnoreCase) ||
			line.Contains("No connection could be made", StringComparison.OrdinalIgnoreCase) ||
			line.Contains("JSON không hợp lệ", StringComparison.OrdinalIgnoreCase) ||
			line.Contains("main: model loaded", StringComparison.OrdinalIgnoreCase) ||
			line.Contains("server is listening", StringComparison.OrdinalIgnoreCase);
	}

	private ErisServiceConfig BuildServiceConfig()
	{
		SyncSettingsInputsToFields();
		return new ErisServiceConfig
		{
			PythonExecutable = PythonExecutable,
			VisionScriptPath = VisionScriptPath,
			EnableRemoteCognitionApi = EnableRemoteCognitionApi,
			EnableTts = _settingsTtsEnabled,
			TtsVoice = _settingsTtsVoice,
			TtsLanguage = _settingsTtsLanguage,
			TtsQuality = _settingsTtsQuality,
			DefaultRemoteApiKey = DefaultRemoteApiKey,
			RemoteApiProvider = RemoteApiProvider,
			RemoteApiBaseUrl = RemoteApiBaseUrl,
			RemoteApiModelName = RemoteApiModelName,
		};
	}

	private void UpdateServiceButtons()
	{
		RefreshSettingsPanel();
	}

	// Process.Exited chạy trên thread hệ thống. Mọi thao tác UI/restart được đưa
	// về main thread của Godot để tránh crash ngẫu nhiên khi panel đang mở.
	private void OnVisionProcessStatusChanged()
	{
		CallDeferred(nameof(UpdateServiceButtons));
	}

	private void OnVisionProcessUnexpectedExit()
	{
		CallDeferred(nameof(ScheduleVisionRestartAfterCrash));
	}

	private async void ScheduleVisionRestartAfterCrash()
	{
		if (!AutoRestartVisionOnCrash || _visionRestartPending || !IsInsideTree())
			return;
		_visionRestartPending = true;
		SetSettingsStatus("Brain vừa thoát bất thường. Eris sẽ thử khởi động lại sau 2 giây.");
		await ToSignal(GetTree().CreateTimer(2.0), SceneTreeTimer.SignalName.Timeout);
		_visionRestartPending = false;
		if (AutoRestartVisionOnCrash && (_processes == null || !_processes.IsVisionRunning))
		{
			StartVisionProcess();
			SetSettingsStatus("Đã tự khởi động lại Brain sau lỗi.");
		}
	}
}
