Attribute VB_Name = "ShapeIDs"
Option Explicit

' Import into a .pptm, then activate the diagram before running either macro.
' Tags identify our temporary overlays. Never change the diagram shapes.
Private Const BadgeTag As String = "BPMN_PPTX_SHAPE_ID_V1"
Private Const BadgeHeight As Single = 13

Public Sub ShowShapeIDs()
    Dim deck As Presentation, page As Slide, item As Shape
    Dim index As Long, originalCount As Long
    Set deck = ActivePresentation
    For Each page In deck.Slides
        RemoveBadges page
        originalCount = page.Shapes.Count
        For index = 1 To originalCount
            Set item = page.Shapes(index)
            If IsRelevant(item) Then
                AddBadge page, item, deck.PageSetup.SlideWidth, deck.PageSetup.SlideHeight
            End If
        Next index
    Next page
End Sub

Public Sub ClearShapeIDs()
    Dim page As Slide
    For Each page In ActivePresentation.Slides
        RemoveBadges page
    Next page
End Sub

Private Sub RemoveBadges(ByVal page As Slide)
    Dim index As Long
    For index = page.Shapes.Count To 1 Step -1
        If page.Shapes(index).Tags(BadgeTag) = "YES" Then page.Shapes(index).Delete
    Next index
End Sub

Private Function IsNode(ByVal item As Shape) As Boolean
    Dim fields() As String
    fields = Split(UCase$(item.Name), ":")
    If UBound(fields) < 1 Then Exit Function
    If fields(0) <> "BPMN" Then Exit Function
    Select Case fields(1)
        Case "START", "END", "TASK", "XOR", "AND", "OR"
            IsNode = True
    End Select
End Function

Private Function ContainsNode(ByVal item As Shape) As Boolean
    Dim child As Shape
    If IsNode(item) Then
        ContainsNode = True
    ElseIf item.Type = msoGroup Then
        For Each child In item.GroupItems
            If ContainsNode(child) Then
                ContainsNode = True
                Exit Function
            End If
        Next child
    End If
End Function

Private Function IsRelevant(ByVal item As Shape) As Boolean
    If item.Connector <> msoTrue Then
        IsRelevant = ContainsNode(item)
    ElseIf Left$(UCase$(item.Name), 10) = "BPMN:FLOW:" Then
        ' Named flows get a badge even when an endpoint is detached (E004).
        IsRelevant = True
    Else
        With item.ConnectorFormat
            If .BeginConnected And .EndConnected Then
                IsRelevant = IsNode(.BeginConnectedShape) And IsNode(.EndConnectedShape)
            End If
        End With
    End If
End Function

Private Function Clamp(ByVal value As Single, ByVal maximum As Single) As Single
    If value > maximum Then value = maximum
    If value < 0 Then value = 0
    Clamp = value
End Function

Private Function FreeSpace(ByVal page As Slide, ByVal x As Single, _
                           ByVal y As Single, ByVal w As Single) As Boolean
    Dim other As Shape
    For Each other In page.Shapes
        If other.Connector <> msoTrue Then
            If x + w > other.Left And x < other.Left + other.Width Then
                If y + BadgeHeight > other.Top And y < other.Top + other.Height Then Exit Function
            End If
        End If
    Next other
    FreeSpace = True
End Function

Private Function IsJoin(ByVal page As Slide, ByVal item As Shape) As Boolean
    Dim link As Shape, inputs As Long
    For Each link In page.Shapes
        If link.Connector = msoTrue Then
            With link.ConnectorFormat
                If .EndConnected Then
                    If .EndConnectedShape.Id = item.Id Then inputs = inputs + 1
                    If inputs > 1 Then
                        IsJoin = True
                        Exit Function
                    End If
                End If
            End With
        End If
    Next link
End Function

Private Sub AddBadge(ByVal page As Slide, ByVal item As Shape, _
                     ByVal pageWidth As Single, ByVal pageHeight As Single)
    Dim badge As Shape, caption As String
    Dim x As Single, y As Single, w As Single, gap As Single
    caption = "#" & CStr(item.Id)
    w = 5 + Len(caption) * 6
    If item.Connector = msoTrue Then
        x = item.Left + (item.Width - w) / 2
        y = item.Top + item.Height / 2
        If item.Height > item.Width Then
            y = y - BadgeHeight / 2
            gap = w / 2 + 2 + (BadgeHeight / 2) * item.Width / item.Height
            If x + gap + w > pageWidth Or Not FreeSpace(page, x + gap, y, w) Then gap = -gap
            x = x + gap
        Else
            gap = 2
            If item.Width > 0 Then gap = gap + (w / 2) * item.Height / item.Width
            If y < BadgeHeight + gap Or Not FreeSpace(page, x, y - BadgeHeight - gap, w) Then
                y = y + gap
            Else
                y = y - BadgeHeight - gap
            End If
        End If
    Else
        x = item.Left
        y = item.Top - BadgeHeight - 1
        If item.Type = msoAutoShape Then
            If item.AutoShapeType = msoShapeDiamond Then
                ' Keep the ID away from the branch arrowheads.
                If IsJoin(page, item) Then
                    x = item.Left + item.Width - w / 2
                Else
                    x = item.Left - w / 3
                End If
                y = item.Top - BadgeHeight * 0.7
            End If
        End If
        If y < 0 Then y = item.Top + item.Height + 1
    End If

    Set badge = page.Shapes.AddShape(msoShapeRectangle, Clamp(x, pageWidth - w), _
                                    Clamp(y, pageHeight - BadgeHeight), w, BadgeHeight)
    With badge
        .Tags.Add BadgeTag, "YES"
        .Name = "Shape ID " & caption
        .Fill.Solid
        .Fill.ForeColor.RGB = RGB(255, 255, 255)
        .Line.Visible = msoFalse
        .Shadow.Visible = msoFalse
        With .TextFrame
            .AutoSize = ppAutoSizeNone
            .WordWrap = msoFalse
            .MarginTop = 0
            .MarginBottom = 0
            .MarginLeft = 0
            .MarginRight = 0
            .VerticalAnchor = msoAnchorMiddle
            With .TextRange
                .Text = caption
                .ParagraphFormat.Alignment = ppAlignCenter
                .Font.Name = "Arial"
                .Font.Size = 10
                .Font.Bold = msoTrue
                .Font.Color.RGB = RGB(210, 0, 0)
            End With
        End With
    End With
End Sub
