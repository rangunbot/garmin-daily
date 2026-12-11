;;; garmin-restclient.el --- fresh Garmin tokens for restclient-mode  -*- lexical-binding: t; -*-

;;; Commentary:

;; restclient-mode cannot refresh a JWT, and Garmin's bearer token lasts about a
;; day. So the buffer you send from is a rendered copy: this calls
;; `garmin_http.py render' and opens the result. Re-render whenever a request
;; comes back 401.
;;
;; Setup:
;;
;;   (add-to-list 'load-path "~/src/garmin-daily/restclient")
;;   (require 'garmin-restclient)
;;   (with-eval-after-load 'restclient
;;     (define-key restclient-mode-map (kbd "C-c C-r") #'garmin-restclient-render-here))
;;
;; Then: M-x garmin-restclient-open, point at a request, C-c C-c to send it.
;; C-c C-r re-renders in place if the token went stale.
;;
;; The rendered file lives outside the repo (~/.garmin.http, mode 600) because
;; it contains a live credential after the first send.

;;; Code:

(declare-function restclient-mode "restclient")

(defgroup garmin-restclient nil
  "Render the Garmin REST Client collection with a fresh token."
  :group 'tools
  :prefix "garmin-restclient-")

(defcustom garmin-restclient-repo
  (expand-file-name "~/src/garmin-daily")
  "Checkout of the garmin-daily repo."
  :type 'directory)

(defcustom garmin-restclient-python
  (expand-file-name "~/venvs/garmin/bin/python")
  "Python interpreter that has garminconnect installed."
  :type 'file)

(defcustom garmin-restclient-file
  (expand-file-name "~/.garmin.http")
  "Where the rendered collection is written."
  :type 'file)

(defcustom garmin-restclient-args '("render")
  "Arguments for garmin_http.py."
  :type '(repeat string))

(defun garmin-restclient--render ()
  "Run the renderer. Signal an error with its output when it fails."
  (let* ((default-directory garmin-restclient-repo)
         (program (expand-file-name "garmin_http.py" garmin-restclient-repo))
         (args (append garmin-restclient-args (list "--out" garmin-restclient-file)))
         (output (with-output-to-string
                   (with-current-buffer standard-output
                     (let ((code (apply #'call-process
                                        garmin-restclient-python nil t nil
                                        program args)))
                       (unless (zerop code)
                         (error "garmin render failed (%d): %s" code
                                (string-trim (buffer-string)))))))))
    (string-trim output)))

(defun garmin-restclient-render (&optional _arg)
  "Render a fresh ~/.garmin.http and visit it in restclient-mode.
With a prefix argument, ask for the reference date first."
  (interactive "P")
  (let ((message-log-max nil))
    (message "%s" (garmin-restclient--render)))
  (find-file garmin-restclient-file)
  ;; restclient.el is a package install (M-x package-install RET restclient),
  ;; not built in — the render itself must work without it.
  (when (fboundp 'restclient-mode)
    (restclient-mode)))

;;;###autoload
(defun garmin-restclient-open (&optional _arg)
  "Render then open the Garmin REST Client collection."
  (interactive "P")
  (garmin-restclient-render))

(defun garmin-restclient-render-here ()
  "Re-render in place and revert the current buffer.
The point of this one: you are mid-session, the token expired, and you do
not want to lose your place in the file."
  (interactive)
  (let ((message-log-max nil))
    (message "%s" (garmin-restclient--render)))
  (when (derived-mode-p 'restclient-mode)
    (revert-buffer t t t))
  (message "Garmin token refreshed"))

(provide 'garmin-restclient)
;;; garmin-restclient.el ends here
