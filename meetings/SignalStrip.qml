import QtQuick

Item {
    id: root
    property var samples: []
    property bool review: false
    property bool dark: false
    property real duration: 0
    signal seek(real seconds)
    Accessible.role: Accessible.Graphic
    Accessible.name: review ? "Speech activity by chapter" : "Recent audio level"
    Row {
        anchors.fill: parent
        spacing: 2
        Repeater {
            model: root.review ? 80 : 24
            Rectangle {
                required property int index
                property real sample: root.samples[index] || 0
                width: Math.max(1, (root.width+2)/(root.review ? 80 : 24)-2)
                anchors.verticalCenter: parent.verticalCenter
                height: 3 + (root.height-4)*Math.min(1,sample)
                radius: 2
                color: sample >= 0.99 && !root.review ? "#da7651" :
                       sample > 0 ? (root.dark ? "#80d9b4" : "#26836b") :
                       root.dark ? "#536860" : "#c2d2ce"
                Behavior on height { enabled: !root.review; NumberAnimation { duration: 115 } }
            }
        }
    }
    MouseArea {
        anchors.fill: parent
        enabled: root.review && root.duration > 0
        cursorShape: Qt.PointingHandCursor
        onClicked: mouse => root.seek(root.duration * mouse.x / width)
    }
}
