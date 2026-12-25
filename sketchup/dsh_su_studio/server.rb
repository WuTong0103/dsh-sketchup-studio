# ============================================================================
# DSH SketchUp Studio · server.rb
# ----------------------------------------------------------------------------
# 一个 SketchUp 扩展里的统一桥。合并了两套东西：
#   · dsh-su 的传输层（单线程 timer 轮询、JSON-lines、自动启动、ready.json）
#   · dsh-sketchup-bridge 的命令面（undo/redo/history/measure/focus/select/
#     erase/import/export/shot/preview…，见 ops.rb）
#
# 协议（同一端口，单一信封）：
#   请求：{"id":"a1","cmd":"eval","code":["puts Sketchup.version"]}
#   成功：{"id":"a1","ok":true,"result":{...}}
#   失败：{"id":"a1","ok":false,"error":"...","code":"no_model"}
# 旧的 {"action":..,"args":{..}} 信封在 1.3.0 移除（明确报 legacy_envelope），
# 兼容翻译放在 Python 客户端 sk_client.py 里。桥只监听 127.0.0.1，并使用本机配置中的随机 Token。
#
# 主线程：SketchUp 的 Ruby API 只能在主线程碰。socket 线程只做 I/O，
# 命令在 UI.start_timer 回调里执行（和 dsh-su 的做法一致）。
# ============================================================================
begin
  require 'socket'
  require 'json'
  require 'fileutils'
  require 'securerandom'
rescue LoadError
  # stdlib，SketchUp 里不会缺。
end

module DSH
  module SuStudio
    # ⚠️ 这里**不能**用 `unless defined?(EXT_DIR)` 之类的守卫：main.rb / 其它扩展
    # 可能在 Object 上定义了同名常量，`defined?` 沿祖先链找到它 → 本模块的常量
    # 被跳过 → `DSH::SuStudio::EXT_DIR` 变成 uninitialized（实测踩过：
    # 扩展静默不启动，日志里只有 NameError）。一律直接赋值。
    EXT_DIR  = File.dirname(__FILE__).freeze
    DATA_DIR = ((ENV['LOCALAPPDATA'] || ENV['TEMP'] || '.').tr('\\', '/') + '/dsh-su-studio').freeze
    VERSION  = (File.read(File.join(EXT_DIR, 'VERSION')).strip rescue '0.0.0').freeze
    HOST     = '127.0.0.1'.freeze

    # Node / Python / Ruby 共用的配置真源。首次启动时生成随机 Token；
    # Node / Python 客户端从同一份配置读取并携带 Token。
    CONFIG_PATH = File.join(DATA_DIR, 'config.json').freeze
    CONFIG = begin
      FileUtils.mkdir_p(DATA_DIR) rescue nil
      cfg = File.file?(CONFIG_PATH) ? (JSON.parse(File.read(CONFIG_PATH)) rescue {}) : {}
      cfg = {} unless cfg.is_a?(Hash)
      unless cfg['token'].is_a?(String) && cfg['token'].bytesize >= 32
        cfg['token'] = SecureRandom.hex(32)
        File.open(CONFIG_PATH, 'w') { |f| f.write(JSON.pretty_generate(cfg)) }
      end
      cfg
    rescue StandardError
      {}
    end
    PORT = begin
      value = (CONFIG['port'] || 47321).to_i
      value.between?(1, 65_535) ? value : 47321
    rescue StandardError
      47321
    end
    TOKEN = (CONFIG['token'].is_a?(String) ? CONFIG['token'] : '').freeze
    MAX_REQUEST_BYTES = 1_048_576
    MAX_CLIENTS = 16
    CLIENT_IDLE_SECONDS = 30.0

    ROOT    = DATA_DIR
    LOG     = File.join(DATA_DIR, 'logs', 'bridge.log').freeze
    LOG_MAX_BYTES = 2 * 1024 * 1024
    READY   = File.join(DATA_DIR, 'logs', 'ready.json').freeze
    TMP     = File.join(DATA_DIR, 'tmp').freeze
    IN2M    = 0.0254
    M2IN    = 39.37007874015748

    # 业务错误：带上机器可读的 code，bridge 客户端按 code 分支。
    class Error < StandardError
      attr_reader :code

      def initialize(code, msg)
        @code = code
        super(msg)
      end
    end

    # 捕获 $stdout：eval 里的 puts / p 会回传给调用方，而不是消失在
    # SketchUp 的 Ruby 控制台里（借用 dsh-sketchup-bridge 的实现）。
    class Capture
      attr_accessor :orig

      def initialize
        @buf = []
        @orig = nil
      end

      def write(str)
        s = str.to_s
        @buf << s
        @orig.write(s) if @orig && !@orig.equal?(self)
        s.length
      end

      def <<(str)
        write(str)
        self
      end

      def print(*a)
        write(a.join)
      end

      def puts(*a)
        if a.empty?
          write("\n")
        else
          a.each do |x|
            s = x.to_s
            write(s.end_with?("\n") ? s : "#{s}\n")
          end
        end
        nil
      end

      def printf(fmt, *a)
        write(format(fmt, *a))
      end

      def flush
        self
      end

      def sync
        true
      end

      def sync=(v)
        v
      end

      def tty?
        false
      end

      def isatty
        false
      end

      def fileno
        nil
      end

      def close
        nil
      end

      def closed?
        false
      end

      def string
        @buf.join
      end

      def clear
        @buf.clear
        self
      end

      def digest(limit = 1_000_000)
        s = string
        return s if s.length <= limit
        head = s[0, limit / 2]
        tail = s[-limit / 2, limit / 2]
        "#{head}\n...[已截断 #{s.length - limit} 字符]...\n#{tail}"
      end
    end

    class << self
      attr_reader :timer, :server

      # ---- lifecycle ------------------------------------------------------
      def startup
        return if @timer
        FileUtils.mkdir_p(File.dirname(LOG)) rescue nil
        FileUtils.mkdir_p(TMP) rescue nil
        if TOKEN.empty?
          log('bridge token unavailable; refusing to start without authentication')
          return
        end

        # 扩展目录必须一直在 $LOAD_PATH 上：pipeline 的 build_from_plan.rb /
        # dsh_parts.rb shim 会 `require 'su_parts'`；放在 startup 里，
        # 任意命令顺序都成立（实测：之前只有 su_run 过之后才碰巧能跑）。
        $LOAD_PATH.unshift(EXT_DIR) unless $LOAD_PATH.include?(EXT_DIR)
        rotate_log_if_needed

        begin
          @server = TCPServer.new(HOST, PORT)
        rescue Errno::EADDRINUSE
          log("port #{PORT} already in use; bridge not started")
          return
        rescue StandardError => e
          log("bind failed: #{e.class}: #{e.message}")
          return
        end

        begin
          @server.setsockopt(Socket::SOL_SOCKET, Socket::SO_REUSEADDR, true)
        rescue StandardError
          nil
        end

        @clients = []
        @counters = { requests: 0, served: 0, failed: 0, last_error: nil, last_action: nil, last_at: nil }
        @timer = UI.start_timer(0.1, true) { poll }
        write_ready
        log("studio bridge #{VERSION} listening on #{HOST}:#{PORT} pid=#{Process.pid} " \
            "sketchup=#{Sketchup.version} ruby=#{RUBY_VERSION}")
      end

      # Ops::ACTIONS['status'] 需要它。
      def status
        {
          version: VERSION,
          port: PORT,
          workspace: Ops::Paths.workspace,
          client: !(@clients || []).empty?,
          requests: @counters ? @counters[:requests] : 0,
          served: @counters ? @counters[:served] : 0,
          failed: @counters ? @counters[:failed] : 0,
          last_action: @counters ? @counters[:last_action] : nil,
          last_error: @counters ? @counters[:last_error] : nil
        }
      end

      def count(kind, action, error = nil)
        return unless @counters
        @counters[:requests] += 1 if kind == :request
        @counters[:served] += 1 if kind == :served
        @counters[:failed] += 1 if kind == :failed
        @counters[:last_action] = action
        @counters[:last_at] = Time.now.to_s if kind == :request
        @counters[:last_error] = error if error
      end

      def log(msg)
        @log_lines = (@log_lines || 0) + 1
        rotate_log_if_needed if (@log_lines % 200).zero?
        File.open(LOG, 'a') do |f|
          f.puts("[#{Time.now.strftime('%Y-%m-%d %H:%M:%S.%L')}] #{msg}")
        end
      rescue StandardError
        nil
      end

      # 日志轮转：超过 2 MB 就把 bridge.log 挪成 bridge.log.1（只保留一份）。
      # 不轮转的话，长期高频调用会无限增长（没人会去看 100 MB 的日志）。
      def rotate_log_if_needed
        return false unless File.file?(LOG)
        return false if File.size(LOG) <= LOG_MAX_BYTES

        backup = "#{LOG}.1"
        begin
          File.delete(backup) if File.file?(backup)
          File.rename(LOG, backup)
          true
        rescue StandardError
          # 轮转失败不影响桥本身；下次再试。
          false
        end
      end

      def write_ready
        payload = {
          'version' => VERSION, 'port' => PORT, 'pid' => Process.pid,
          'sketchup' => Sketchup.version, 'ruby' => RUBY_VERSION,
          'extension_version' => VERSION, 'host' => HOST,
          'protocol' => 'cmd',
          'workspace' => (Ops::Paths.workspace rescue nil),
          'time' => Time.now.to_s
        }
        File.open(READY, 'w') { |f| f.write(JSON.generate(payload)) }
      rescue StandardError
        nil
      end

      # ---- transport ------------------------------------------------------
      def poll
        accept_clients
        @clients.reject! { |c| service_client(c) }
      rescue Exception => e # SyntaxError/LoadError are not StandardError
        log("poll error #{e.class}: #{e.message}")
      end

      def accept_clients
        return unless @server
        loop do
          begin
            sock = @server.accept_nonblock
            if @clients.length >= MAX_CLIENTS
              sock.close rescue nil
              log('connection rejected: client limit reached')
            else
              now = Time.now.to_f
              @clients << { sock: sock, buf: '', accepted_at: now, last_activity: now }
            end
          rescue IO::WaitReadable, Errno::EINTR
            break
          rescue StandardError => e
            log("accept error #{e.class}: #{e.message}")
            break
          end
        end
      end

      # returns true when the client must be dropped
      def service_client(client)
        closed = false
        if Time.now.to_f - (client[:last_activity] || client[:accepted_at] || Time.now.to_f) > CLIENT_IDLE_SECONDS
          client[:sock].close rescue nil
          return true
        end
        begin
          loop do
            chunk = client[:sock].read_nonblock(65_536)
            break if chunk.nil?
            client[:last_activity] = Time.now.to_f
            client[:buf] << chunk
            if client[:buf].bytesize > MAX_REQUEST_BYTES && !client[:buf].include?("\n")
              log('client dropped: request exceeds size limit')
              client[:sock].close rescue nil
              return true
            end
          end
        rescue IO::WaitReadable
          # no data right now
        rescue EOFError
          closed = true
        rescue StandardError
          closed = true
        end

        while (idx = client[:buf].index("\n"))
          line = client[:buf].slice!(0..idx).chomp
          if line.bytesize > MAX_REQUEST_BYTES
            log('client request rejected: line exceeds size limit')
            client[:sock].write(JSON.generate({ 'id' => nil, 'ok' => false, 'error' => 'request exceeds 1 MiB', 'code' => 'request_too_large' }) + "\n") rescue nil
            closed = true
            break
          end
          next if line.strip.empty?
          resp = dispatch(line)
          begin
            client[:sock].write(JSON.generate(resp) + "\n")
          rescue StandardError
            closed = true
          end
        end

        if client[:buf].bytesize > MAX_REQUEST_BYTES
          log('client dropped: buffered request exceeds size limit')
          closed = true
        end

        if closed
          begin
            client[:sock].close
          rescue StandardError
            nil
          end
        end
        closed
      end

      def authorized_request?(req)
        return false if TOKEN.empty?
        supplied = req.delete('token').to_s
        return false unless supplied.bytesize == TOKEN.bytesize
        diff = 0
        TOKEN.bytes.zip(supplied.bytes) { |a, b| diff |= (a ^ b) }
        diff == 0
      end

      # ---- dispatch -------------------------------------------------------
      # 1.3.0 起只有一种信封：{"id":..,"cmd":..,...}。
      # 旧的 {"action":..,"args":{..}} 由 Python 客户端（sk_client.py）在边界翻译，
      # 服务端不再维护两条 dispatch —— 两边行为不会再各自漂移。
      def dispatch(line)
        req = JSON.parse(line)
        raise Error.new('bad_request', 'request must be a JSON object') unless req.is_a?(Hash)
        unless authorized_request?(req)
          raise Error.new('unauthorized', 'bridge token is missing or invalid; refresh DSH bridge config and restart SketchUp')
        end
        if req.key?('action')
          raise Error.new('legacy_envelope',
                          'action envelope removed in 1.3.0; use {"cmd": ...} (upgrade sk_client.py)')
        end
        dispatch_cmd(req)
      rescue JSON::ParserError => e
        { 'id' => nil, 'ok' => false, 'error' => "JSON::ParserError: #{e.message}" }
      rescue Error => e
        { 'id' => (req.is_a?(Hash) ? req['id'] : nil), 'ok' => false, 'error' => e.message, 'code' => e.code }
      rescue Exception => e # noqa: Lint/RescueException —— 必须把错误回给客户端
        { 'id' => nil, 'ok' => false, 'error' => "#{e.class}: #{e.message}" }
      end

      def dispatch_cmd(req)
        cmd = req['cmd'].to_s
        raise Error.new('bad_request', 'missing cmd') if cmd.empty?
        count(:request, cmd)
        handler = {
          'ping' => :cmd_ping, 'info' => :cmd_info, 'setup' => :cmd_setup,
          'reset' => :cmd_reset, 'run' => :cmd_run, 'eval' => :cmd_eval,
          'texture' => :cmd_texture, 'camera' => :cmd_camera,
          'save' => :cmd_save, 'capture' => :cmd_capture, 'shot' => :cmd_capture,
          'status' => :cmd_status, 'open' => :cmd_open,
          'new' => :cmd_new, 'quit' => :cmd_quit, 'reload' => :cmd_reload,
          'history' => :cmd_history, 'undo' => :cmd_undo, 'redo' => :cmd_redo,
          'measure' => :cmd_measure, 'focus' => :cmd_focus, 'select' => :cmd_select,
          'erase' => :cmd_erase, 'import' => :cmd_import, 'export' => :cmd_export,
          'help' => :cmd_help
        }[cmd]
        raise Error.new('unknown_cmd', "unknown cmd '#{cmd}'") unless handler
        result = send(handler, req)
        count(:served, cmd)
        { 'id' => req['id'], 'ok' => true, 'result' => json_safe(result) }
      rescue Error => e
        count(:failed, cmd, "#{e.code}: #{e.message}")
        { 'id' => req['id'], 'ok' => false, 'error' => e.message, 'code' => e.code,
          'backtrace' => Array(e.backtrace).first(12) }
      rescue Exception => e
        count(:failed, cmd, "#{e.class}: #{e.message}")
        log("cmd #{cmd} failed #{e.class}: #{e.message}\n#{Array(e.backtrace).first(8).join("\n")}")
        { 'id' => req['id'], 'ok' => false, 'error' => "#{e.class}: #{e.message}",
          'backtrace' => Array(e.backtrace).first(12) }
      end

      # ---- run / eval -----------------------------------------------------
      def cmd_ping(_req)
        data = Ops::ACTIONS['ping'].call(self, {})
        data.merge('port' => PORT, 'extension_version' => VERSION,
                   'pid' => Process.pid, 'host' => HOST)
      end

      def cmd_status(_req)
        cmd_ping({}).merge('status' => status)
      end

      # su_run：跑一个 .rb 文件，$ARGS 传入参数，$dsh_result 回传证据。
      # 复用 ops 的 eval（操作包 + stdout 捕获 + 变更统计），所以撤销仍是一步。
      def cmd_run(req)
        script = req['script'].to_s
        unless Ops.inside_workspace?(script) || req['allow_outside'] == true
          raise Error.new('outside_workspace', "拒绝读取工作区之外的脚本: #{script}")
        end
        raise Error.new('not_found', "script not found: #{script}") unless File.file?(script)
        preflight_syntax!(script)
        $ARGS = req['args'] || {}
        $LOAD_PATH.unshift(EXT_DIR) unless $LOAD_PATH.include?(EXT_DIR)
        purge_kit_cache
        t0 = Time.now
        backup = req['backup'] == false ? nil : backup_model!
        preview = req['preview'] ? true : false
        data = Ops::ACTIONS['eval'].call(self, {
                                           'code' => ["load(#{script.inspect})"],
                                           'undo' => req.key?('undo') ? req['undo'] : true,
                                           'op_name' => req['op_name'] || 'DSH run',
                                           'print' => false,
                                           'preview' => preview
                                         })
        $dsh_result = pick(data, :result)
        {
          'script' => script,
          'elapsed_ms' => ((Time.now - t0) * 1000).round(1),
          'result' => $dsh_result,
          'changed' => pick(data, :changed),
          'counts_after' => pick(data, :counts_after),
          'output' => pick(data, :output),
          'preview' => preview,
          'preview_note' => pick(data, :preview_undo),
          'backup' => backup
        }
      end

      # 执行任务前把当前模型复制到 data/backups；不改变当前文档路径。
      # 优先 save_copy；没有该 API 时退回复制当前 .skp 文件。
      def backup_model!
        require 'fileutils'
        m = Sketchup.active_model
        raise Error.new('no_model', 'no active model to back up') if m.nil?
        dir = File.join(DATA_DIR, 'backups')
        FileUtils.mkdir_p(dir)
        stamp = Time.now.strftime('%Y%m%d-%H%M%S')
        target = File.join(dir, "model-#{stamp}.skp")
        if m.respond_to?(:save_copy)
          ok = m.save_copy(target)
          return { 'path' => target, 'bytes' => (File.exist?(target) ? File.size(target) : 0) } if ok && File.exist?(target) && File.size(target).positive?
        end
        src = (m.path rescue nil)
        if src && File.file?(src)
          FileUtils.cp(src, target)
          return { 'path' => target, 'bytes' => File.size(target) } if File.size(target).positive?
        end
        { 'path' => nil, 'bytes' => 0, 'warning' => '当前模型未保存，无法建立备份' }
      rescue StandardError => e
        { 'path' => nil, 'bytes' => 0, 'warning' => "备份失败：#{e.class}: #{e.message}" }
      end

      # ops.rb 的返回值是 symbol 键（upstream 风格），JSON 序列化后才变字符串。
      # 所以内部取值两种键都要认，否则 changed/counts 永远是 nil。
      def pick(hash, key)
        return nil unless hash.is_a?(Hash)
        hash.key?(key) ? hash[key] : hash[key.to_s]
      end

      def cmd_eval(req)
        code = req['code']
        raise Error.new('bad_args', 'code must not be empty') if code.nil? || code.to_s.strip.empty?
        # 扩展目录必须在 $LOAD_PATH 上：build_from_json.py / build_from_plan.rb
        # 会 require 'su_parts'（或 load 我们塞进 pipeline 的 dsh_parts.rb shim）。
        $LOAD_PATH.unshift(EXT_DIR) unless $LOAD_PATH.include?(EXT_DIR)
        purge_kit_cache
        args = { 'code' => code, 'op_name' => req['op_name'] || 'DSH eval' }
        args['preview'] = true if req['preview']
        args['undo'] = req['undo'] if req.key?('undo')
        args['print'] = true if req['print']
        data = Ops::ACTIONS['eval'].call(self, args)
        data.is_a?(Hash) ? data : { 'result' => data }
      end

      def cmd_texture(req)
        Ops::ACTIONS['texture'].call(self, req)
      end

      def cmd_camera(req)
        Ops::ACTIONS['camera'].call(self, req)
      end

      # ---- model lifecycle ------------------------------------------------
      def cmd_setup(req)
        m = model!
        unit = req['length_unit'] || 4 # 4 = metres（显示单位；全部工具仍按 mm 通信）
        opts = m.options['UnitsOptions']
        opts['LengthUnit']      = unit
        opts['LengthFormat']    = 0
        opts['LengthPrecision'] = 3
        opts['AngleUnit']       = 0
        { 'length_unit' => unit, 'ok' => true, 'model' => cmd_info({})['model'] }
      end

      def cmd_reset(_req)
        m = model!
        m.entities.clear!
        begin
          m.definitions.purge_unused
        rescue StandardError
          nil
        end
        begin
          m.materials.purge_unused
        rescue StandardError
          nil
        end
        begin
          m.active_layer = m.layers[0] if m.layers.size > 0
        rescue StandardError
          nil
        end
        { 'entities_total' => m.entities.size, 'tags' => m.layers.size,
          'materials' => m.materials.size, 'title' => m.title }
      end

      # ---- info：同一份数据同时满足两边 -------------------------------
      # DSH 侧读 result.model.bounds_m（米）；bridge/Python 侧读 counts/entities/
      # model_bbox（毫米）。所以两边都给，不做两次采集。
      def cmd_info(req)
        m = Sketchup.active_model
        base = { 'version' => VERSION, 'pid' => Process.pid,
                 'sketchup' => Sketchup.version, 'ruby' => RUBY_VERSION,
                 'extension_version' => VERSION, 'has_model' => !m.nil? }
        return base if m.nil?

        scope = (req['scope'] || 'top').to_s
        limit = (req['limit'] || 40).to_i
        limit = 40 if limit <= 0
        data = Ops::ACTIONS['info'].call(self, { 'scope' => scope, 'limit' => limit })
        bb = m.bounds
        empty = m.entities.size.zero?
        data['version'] = VERSION
        data['pid'] = Process.pid
        data['has_model'] = true
        data['workspace'] = (Ops::Paths.workspace rescue nil)
        data['model'] = {
          'title' => m.title, 'path' => m.path, 'modified' => m.modified?,
          'length_unit' => (m.options['UnitsOptions']['LengthUnit'] rescue nil),
          'entities_total' => m.entities.size,
          'materials' => m.materials.size,
          'tags' => m.layers.size,
          'bounds_m' => empty ? nil : {
            'min' => pt_m(bb.min), 'max' => pt_m(bb.max),
            'size' => [((bb.max.x - bb.min.x) * IN2M).round(6),
                       ((bb.max.y - bb.min.y) * IN2M).round(6),
                       ((bb.max.z - bb.min.z) * IN2M).round(6)]
          }
        }
        base.merge(data)
      end

      # ---- files ----------------------------------------------------------
      def cmd_save(req)
        path = req['path'].to_s
        raise Error.new('bad_args', 'save needs an absolute .skp path') if path.empty?
        # 路径校验/建目录统一交给 Ops::ACTIONS['save']（先校验，后 mkdir）。
        Ops::ACTIONS['save'].call(self, { 'path' => path,
                                          'overwrite' => req.key?('overwrite') ? req['overwrite'] : true,
                                          'allow_outside' => req['allow_outside'] == true })
      end

      def cmd_capture(req)
        name = req['name'].to_s
        path = req['path'].to_s
        if path.empty?
          raise Error.new('bad_args', 'capture needs a path or a name') if name.empty?
          safe = name.gsub(/[^0-9A-Za-z_\-]/, '_')
          path = File.join(Ops::Paths.shots, "#{safe}.png")
        end
        # 先不建目录：由 shot 动作在通过工作区校验之后再 mkdir。
        args = {
          'path' => path,
          'width' => (req['width'] || 1280).to_i,
          'height' => (req['height'] || 800).to_i,
          'zoom' => req.key?('zoom') ? req['zoom'] : true,
          'restore' => req.key?('restore') ? req['restore'] : false
        }
        args['camera'] = req['camera'] if req['camera'].is_a?(Hash)
        args['render_mode'] = req['render_mode'] if req['render_mode']
        args['allow_outside'] = req['allow_outside'] == true
        Ops::ACTIONS['shot'].call(self, args)
      end

      def cmd_open(req)
        path = req['path'].to_s
        unless Ops.inside_workspace?(path) || req['allow_outside'] == true
          raise Error.new('outside_workspace', "拒绝读取工作区之外的模型: #{path}")
        end
        raise Error.new('not_found', "file not found: #{path}") unless File.file?(path)
        raise Error.new('unsupported', 'Sketchup.open_file not available') unless Sketchup.respond_to?(:open_file)
        Sketchup.open_file(path)
        { 'path' => path, 'title' => (Sketchup.active_model.title rescue nil) }
      end

      def cmd_new(_req)
        raise Error.new('unsupported', 'Sketchup.file_new not available') unless Sketchup.respond_to?(:file_new)
        Sketchup.file_new
        { 'title' => (Sketchup.active_model.title rescue nil) }
      end

      def cmd_quit(_req)
        log('quit requested')
        UI.start_timer(0.3, false) do
          begin
            m = Sketchup.active_model
            if m && m.modified?
              FileUtils.mkdir_p(TMP)
              m.save(File.join(TMP, 'quit_autosave.skp'))
            end
          rescue StandardError => e
            log("quit autosave skipped: #{e.class}: #{e.message}")
          end
          begin
            Sketchup.quit
          rescue StandardError => e
            log("quit error #{e.class}: #{e.message}")
          end
        end
        { 'quitting' => true, 'pid' => Process.pid }
      end

      # ---- 新命令：直接转发给 ops，参数来自 cmd 信封的顶层 ------------
      def cmd_history(_req)
        Ops::ACTIONS['history'].call(self, {})
      end

      def cmd_undo(req)
        Ops::ACTIONS['undo'].call(self, { 'count' => (req['count'] || 1).to_i })
      end

      def cmd_redo(req)
        Ops::ACTIONS['redo'].call(self, { 'count' => (req['count'] || 1).to_i })
      end

      def cmd_measure(req)
        Ops::ACTIONS['measure'].call(self, { 'from' => req['from'], 'to' => req['to'] })
      end

      def cmd_focus(req)
        args = {}
        args['ids'] = req['ids'] if req['ids']
        args['id'] = req['id'] if req['id']
        Ops::ACTIONS['focus'].call(self, args)
      end

      def cmd_select(req)
        Ops::ACTIONS['select'].call(self, { 'ids' => req['ids'] })
      end

      def cmd_erase(req)
        args = {}
        if req['all']
          args['all'] = true
          args['confirm'] = req['confirm'] ? true : false
        else
          args['ids'] = req['ids']
        end
        Ops::ACTIONS['erase'].call(self, args)
      end

      def cmd_import(req)
        Ops::ACTIONS['import'].call(self, { 'path' => req['path'],
                                           'allow_outside' => req['allow_outside'] == true })
      end

      def cmd_export(req)
        Ops::ACTIONS['export'].call(self, { 'path' => req['path'],
                                            'allow_outside' => req['allow_outside'] == true })
      end

      def cmd_help(_req)
        Ops::ACTIONS['help'].call(self, {})
      end

      def cmd_reload(_req)
        reload_ops
      end

      # ---- helpers --------------------------------------------------------
      def reload_ops
        path = File.join(EXT_DIR, 'ops.rb')
        raise Error.new('reload', "missing #{path}") unless File.file?(path)
        size = File.size(path)
        raise Error.new('reload', "ops.rb is only #{size} bytes, refusing") if size < 500

        begin
          require 'ripper'
        rescue LoadError
          nil
        end
        if defined?(Ripper) && Ripper.sexp(File.read(path)).nil?
          raise Error.new('reload', 'Ripper syntax precheck failed; old code kept')
        end

        old = Ops::ACTIONS.keys.sort
        load path
        now = Ops::ACTIONS.keys.sort
        log("reload ops ok #{now.length} actions (added=#{now - old}, removed=#{old - now})")
        { 'reloaded' => true, 'version' => VERSION, 'actions' => now,
          'previous_actions' => old, 'added' => now - old, 'removed' => old - now,
          'syntax_checked' => defined?(Ripper) ? true : false }
      end

      def restart!
        begin
          UI.stop_timer(@timer) if @timer
        rescue StandardError
          nil
        end
        @timer = nil
        begin
          @server.close if @server
        rescue StandardError
          nil
        end
        @server = nil
        @clients = []
        startup
      end

      def preflight_syntax!(path)
        RubyVM::InstructionSequence.compile_file(path)
        true
      rescue SyntaxError => e
        raise Error.new('syntax_error', "SyntaxError in #{File.basename(path)}: #{e.message}")
      end

      # require 缓存是 SketchUp 的经典坑：改了 su_kit.rb 旧类还在。
      def purge_kit_cache
        $LOADED_FEATURES.reject! { |f| f.end_with?('su_kit.rb') || f.end_with?('su_parts.rb') }
      end

      def model!
        m = Sketchup.active_model
        raise Error.new('no_model', 'no active model in SketchUp (welcome screen or closing?)') if m.nil?
        m
      end

      def pt_m(pt)
        [pt.x * IN2M, pt.y * IN2M, pt.z * IN2M].map { |v| v.round(6) }
      end

      def safe_text(obj)
        s = obj.to_s.dup.force_encoding(Encoding::UTF_8)
        s.valid_encoding? ? s : s.encode('UTF-8', invalid: :replace, undef: :replace)
      rescue StandardError
        obj.class.name.to_s
      end

      def json_safe(obj, depth = 0)
        return safe_text(obj) if depth > 8
        case obj
        when nil, true, false then obj
        when Integer then obj
        when Float then obj.finite? ? obj : obj.to_s
        when Numeric
          f = obj.to_f
          f.finite? ? f : obj.to_s
        when String then safe_text(obj)
        when Symbol then obj.to_s
        when Geom::Point3d then [obj.x, obj.y, obj.z].map { |v| v.finite? ? v : v.to_s }
        when Geom::Vector3d then [obj.x, obj.y, obj.z].map { |v| v.finite? ? v : v.to_s }
        when Sketchup::Entity
          name = (obj.respond_to?(:name) ? safe_text(obj.name) : '')
          { 'id' => (obj.respond_to?(:entityID) ? obj.entityID : nil),
            'type' => obj.class.name, 'name' => name }
        when Hash
          obj.each_with_object({}) { |(k, v), h| h[safe_text(k)] = json_safe(v, depth + 1) }
        when Array
          obj.map { |v| json_safe(v, depth + 1) }
        else
          safe_text(obj)
        end
      end
    end
  end
end

# ---- load the merged command layer ----------------------------------------
begin
  require File.join(DSH::SuStudio::EXT_DIR, 'ops.rb')
rescue Exception => e # noqa
  # 命令层挂了也要留下证据：写日志 + 把错误挂在常量上，su_status 能看到。
  DSH::SuStudio::OPS_LOAD_ERROR = "#{e.class}: #{e.message}" rescue nil
  begin
    require 'fileutils'
    FileUtils.mkdir_p(File.dirname(DSH::SuStudio::LOG))
    File.open(DSH::SuStudio::LOG, 'a') do |f|
      f.puts("[ops-load-fail] #{e.class}: #{e.message}")
      f.puts(Array(e.backtrace).first(12).join("\n"))
    end
  rescue StandardError
    nil
  end
end

# ---- auto-start once per SketchUp session ---------------------------------
begin
  DSH::SuStudio.startup unless DSH::SuStudio.timer
rescue StandardError => e
  begin
    require 'fileutils'
    _dir = File.join((ENV['LOCALAPPDATA'] || ENV['TEMP'] || '.').tr('\\', '/'),
                     'dsh-su-studio', 'logs')
    FileUtils.mkdir_p(_dir)
    File.open(File.join(_dir, 'bridge.log'), 'a') do |f|
      f.puts("[startup-fail] #{e.class}: #{e.message}")
      f.puts(Array(e.backtrace).first(10).join("\n"))
    end
  rescue StandardError
    nil
  end
end

