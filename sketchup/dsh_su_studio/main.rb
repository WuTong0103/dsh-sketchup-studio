# ============================================================================
# DSH SketchUp Studio  ·  main.rb  (SketchUp extension entry)
# ----------------------------------------------------------------------------
# Loaded by SketchupExtension after the loader registers it. Adds the
# "Extensions -> DSH SketchUp Studio" menu and starts the TCP server.
#
# ⚠️ 菜单里不要用会长时间停留的模态框：SketchUp 的模态对话框会停掉
# UI.start_timer 的事件循环，桥在对话框关掉之前会全部超时（upstream 实测）。
#
# ⚠️ 常量不要叫 EXT_DIR：这是顶层常见名字，`defined?` 会沿祖先链命中
# Object::EXT_DIR，导致本模块常量被跳过（实测：扩展静默不启动）。
# 这里只用局部变量 ext_dir + 模块自己的 DSH::SuStudio::EXT_DIR。
# ============================================================================
require 'sketchup'
require 'extensions'

module DSH
  module SuStudio
    module Menu
      module_function

      def status_text
        info = begin
          DSH::SuStudio.cmd_ping({})
        rescue StandardError => e
          { 'error' => "#{e.class}: #{e.message}" }
        end
        model = begin
          Sketchup.active_model && Sketchup.active_model.title
        rescue StandardError
          nil
        end
        ops = begin
          DSH::SuStudio::Ops::ACTIONS.keys.sort
        rescue StandardError
          []
        end
        lines = []
        lines << "DSH SketchUp Studio #{DSH::SuStudio::VERSION}"
        lines << "Host/Port: #{DSH::SuStudio::HOST}:#{DSH::SuStudio::PORT}"
        lines << "Server PID: #{info['pid'] || '-'}"
        lines << "Model: #{model || '(none)'}"
        lines << "Workspace: #{info['workspace'] || '-'}"
        lines << "Actions (#{ops.length}): #{ops.join(', ')}"
        lines << "Extension: #{DSH::SuStudio::EXT_DIR}"
        lines << "Log: #{DSH::SuStudio::LOG}"
        lines.join("\n")
      end

      def show_status
        require 'cgi'
        text = status_text
        # Modeless HtmlDialog：模态 messagebox 会停掉 UI.start_timer 的事件循环，
        # 框开着的时候桥全部超时（upstream 踩过这个坑）。对话框不挡 timer。
        @dialog ||= UI::HtmlDialog.new(
          dialog_title: 'DSH SketchUp Studio',
          width: 760,
          height: 520,
          style: UI::HtmlDialog::STYLE_DIALOG,
          resizable: true
        )
        html = '<html><body style="margin:0;padding:12px;' \
               'font:12px Consolas,Microsoft YaHei,monospace;white-space:pre-wrap">' \
               "#{CGI.escapeHTML(text)}</body></html>"
        @dialog.set_html(html)
        @dialog.show
      rescue StandardError => e
        DSH::SuStudio.log("status dialog failed: #{e.class}: #{e.message}")
        UI.messagebox("DSH SketchUp Studio\n#{DSH::SuStudio::VERSION}\n(#{e.class}: #{e.message})")
      end

      def open_log_folder
        dir = File.dirname(DSH::SuStudio::LOG)
        begin
          require 'fileutils'
          FileUtils.mkdir_p(dir)
        rescue StandardError
          nil
        end
        UI.openURL("file:///#{dir.tr('\\', '/')}")
      end
    end
  end
end

def dsh_su_studio_log_failure(message)
  require 'fileutils'
  dir = File.join((ENV['LOCALAPPDATA'] || ENV['TEMP'] || '.').tr('\\', '/'),
                  'dsh-su-studio', 'logs')
  FileUtils.mkdir_p(dir)
  File.open(File.join(dir, 'main-load-fail.log'), 'a') do |f|
    f.puts("[#{Time.now}] #{message}")
  end
rescue Exception
  nil
end

begin
  ext_dir = File.dirname(__FILE__)
  require File.join(ext_dir, 'server')

  unless file_loaded?(File.join(ext_dir, 'main.rb'))
    begin
      DSH::SuStudio.startup unless DSH::SuStudio.timer
    rescue StandardError => e
      dsh_su_studio_log_failure("startup failed: #{e.class}: #{e.message}")
    end

    begin
      dsh_menu = UI.menu('Extensions').add_submenu('DSH SketchUp Studio')
      dsh_menu.add_item('Status / 状态') { DSH::SuStudio::Menu.show_status }
      dsh_menu.add_item('Open log folder / 打开日志') { DSH::SuStudio::Menu.open_log_folder }
      dsh_menu.add_separator
      # 重启/重载的结果只进状态栏和日志，不用模态框——桥不该被一个提示框卡住。
      dsh_menu.add_item('Restart server / 重启服务') do
        begin
          DSH::SuStudio.restart!
          UI.statusbar = "DSH SketchUp Studio restarted on #{DSH::SuStudio::HOST}:#{DSH::SuStudio::PORT}"
          DSH::SuStudio.log('menu restart ok')
        rescue StandardError => e
          UI.statusbar = "DSH SketchUp Studio restart failed: #{e.class}: #{e.message}"
          DSH::SuStudio.log("menu restart failed: #{e.class}: #{e.message}")
        end
      end
      dsh_menu.add_item('Reload ops (no restart) / 热重载命令层') do
        begin
          result = DSH::SuStudio.reload_ops
          UI.statusbar = "ops reloaded: #{result['actions'].length} actions"
        rescue StandardError => e
          UI.statusbar = "ops reload failed: #{e.class}: #{e.message}"
          DSH::SuStudio.log("menu reload failed: #{e.class}: #{e.message}")
        end
      end
    rescue StandardError => e
      dsh_su_studio_log_failure("menu setup failed: #{e.class}: #{e.message}")
    end

    file_loaded(File.join(ext_dir, 'main.rb'))
  end
rescue Exception => e
  dsh_su_studio_log_failure("main load failed: #{e.class}: #{e.message}\n#{Array(e.backtrace).first(12).join("\n")}")
end
