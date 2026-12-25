# ============================================================================
# DSH SketchUp Studio  ·  extension loader (Plugins\dsh_su_studio.rb)
# ----------------------------------------------------------------------------
# 注册 "DSH SketchUp Studio" 扩展。实现在同目录的 dsh_su_studio/ 里：
#   main.rb     菜单 / 状态（本目录）
#   server.rb   TCP JSON-lines 服务（两种协议信封）
#   ops.rb      命令实现层（合并自 dsh-sketchup-bridge 0.7.0，可热重载）
#   su_kit.rb   米制建模工具箱（require 'su_kit'）
#   su_parts.rb 构件库：墙/楼板挖洞/螺旋梯/轮廓推拉/union（require 'su_parts'）
#
# 由 DSH 插件 dsh-sketchup-studio 自动安装（su_install_extension / su_ensure），
# 也可以手动把本文件 + dsh_su_studio/ 目录复制到：
#   %APPDATA%\SketchUp\SketchUp <版本>\SketchUp\Plugins\
#
# ⚠️ SketchUp 的 register_extension 会**吞掉** main.rb 里的异常（只进 Ruby
# 控制台），所以我们注册后必须显式验证；失败时自己 load 一次 main.rb 并把
# 真正的错误写进日志 —— 否则就是"扩展装了但什么都没发生"。
# ============================================================================
require 'sketchup'
require 'extensions'

def dsh_su_studio_loader_log(message)
  begin
    log_dir = File.join((ENV['LOCALAPPDATA'] || ENV['TEMP'] || '.').tr('\\', '/'),
                        'dsh-su-studio', 'logs')
    require 'fileutils'
    FileUtils.mkdir_p(log_dir)
    File.open(File.join(log_dir, 'loader.log'), 'a') do |f|
      f.puts("[#{Time.now}] #{message}")
    end
  rescue Exception
    nil
  end
end

begin
  ext_root = File.join(File.dirname(__FILE__), 'dsh_su_studio')
  version_file = File.join(ext_root, 'VERSION')
  version = File.file?(version_file) ? File.read(version_file).strip : '0.0.0'

  unless file_loaded?(__FILE__)
    begin
      extension = SketchupExtension.new('DSH SketchUp Studio',
                                        File.join(ext_root, 'main'))
      extension.version = version
      extension.description = 'One local bridge between SketchUp and DeepSeek Harness (DSH): ' \
                              'inspect/model/screenshot documents (su_* tools) plus the ' \
                              'drawing-to-model toolkit (DXF/plan pipeline, undo/measure/focus).'
      extension.creator = 'DSH'
      extension.copyright = 'MIT'
      Sketchup.register_extension(extension, true)
    rescue Exception => e
      dsh_su_studio_loader_log("register_extension failed: #{e.class}: #{e.message}\n#{Array(e.backtrace).first(8).join("\n")}")
    end

    # 验证 main.rb 真的跑起来了（SketchUp 会吞异常）。没跑起来就自己 load 一次，
    # 以便把真实错误写进日志。
    unless defined?(DSH::SuStudio) && defined?(DSH::SuStudio::VERSION)
      begin
        load File.join(ext_root, 'main.rb')
      rescue Exception => e
        dsh_su_studio_loader_log("main.rb load failed: #{e.class}: #{e.message}\n#{Array(e.backtrace).first(12).join("\n")}")
      end
    end

    unless defined?(DSH::SuStudio) && defined?(DSH::SuStudio::VERSION)
      dsh_su_studio_loader_log('extension registered but DSH::SuStudio is still undefined')
    end

    file_loaded(__FILE__)
  end
rescue Exception => e
  dsh_su_studio_loader_log("loader fatal: #{e.class}: #{e.message}\n#{Array(e.backtrace).first(12).join("\n")}")
end
